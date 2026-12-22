"""Small SmolVLA pilot. No rollout or hardware IO. Read only model-visible fields in LeRobot."""
import sys,os,time,json,math,hashlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import cv2
import pyarrow.parquet as pq
from safetensors.torch import save_file,load_file
from model import *
from importlib.metadata import version

SEED=20261213
OUT=ROOT/'run'
DATA=Path(os.environ.get('SMOL_DATA',str(OUT/'CGXi_right_plush_100')))
H=50
BATCH=16
STRIDE=20
def read(path):return json.loads(path.read_text())
class Bank:
    def __init__(self,small):
        ids=read(DATA/'split_ids.json') if not small else {'train':list(range(5)),'validation':list(range(5,10))}
        self.train,self.val=ids['train'],ids['validation']
        assert not set(self.train).intersection(self.val)
        task={x['task_index']:x['task'] for x in (json.loads(s) for s in (DATA/'meta/tasks.jsonl').read_text().splitlines())}
        assert len(task)==5
        self.rows={}
        self.io=ThreadPoolExecutor(max_workers=3)
        for i in self.train+self.val:
            path=DATA/f'data/chunk-000/episode_{i:06}.parquet'
            tbl=pq.read_table(path)
            state,action=[torch.tensor(tbl[k].to_pylist(),dtype=torch.float32) for k in [STATE,ACTION]]
            assert state.shape==action.shape and state.shape[1]==7 and torch.isfinite(action).all()
            labels=set(tbl['task_index'].to_pylist())
            assert len(labels)==1
            self.rows[i]=(state,action,task[labels.pop()],[tbl[k].combine_chunks() for k in CAM])
        self.stats={}
        for j,k in enumerate((STATE,ACTION)):
            a=torch.cat([self.rows[i][j] for i in self.train])
            self.stats[k]=dict(mean=a.mean(0),std=a.std(0).clamp_min(.01))
    def draw(self,keys,train):
        def sample(key):
            i,t=key
            s,a,task,pixels=self.rows[i]
            ids=torch.arange(t,t+H)
            frames=np.stack([cv2.imdecode(np.frombuffer(v[t].as_py()['bytes'],np.uint8),cv2.IMREAD_COLOR)[:,:,::-1] for v in pixels])
            return s[t],a[ids.clamp_max(len(a)-1)],ids>=len(a),task,frames
        s,a,pad,tasks,frames=zip(*self.io.map(sample,keys))
        images=torch.from_numpy(np.stack(frames)).cuda().permute(0,1,4,2,3).float()/255.
        batch={STATE:torch.stack(s).cuda(),ACTION:torch.stack(a).cuda(),'task':list(tasks),
               'actions_id_pad':torch.stack(pad).cuda()}
        for k,v in zip(CAM,images.unbind(1)):batch[k]=v
        return batch
    def keys(self,ids,rng=None):
        keys=[]
        for i in ids:
            n=len(self.rows[i][0])
            for j in range(0,n,STRIDE):
                t=j if rng is None else int(rng.integers(j,min(n,j+STRIDE)))
                keys.append((i,t))
        if rng is not None:rng.shuffle(keys)
        return keys
@torch.no_grad()
def evaluate(p,ds,quick=False):
    p.eval()
    keys=ds.keys(ds.val)
    if quick:keys=keys[::12]
    differences=[]
    rng=torch.Generator(device='cuda').manual_seed(SEED+1)
    for start in range(0,len(keys),BATCH):
        b=ds.draw(keys[start:start+BATCH],False)
        target=b.pop(ACTION)
        pad=b.pop('actions_id_pad')
        p.reset()
        noise=torch.randn(len(target),H,p.config.max_action_dim,device='cuda',generator=rng)
        with torch.autocast('cuda',dtype=torch.bfloat16):
            out=p.predict_action_chunk(b,noise=noise)
        assert out.shape==target.shape and torch.isfinite(out).all()
        differences.append((out.float()-target).abs()[~pad].cpu())
    e=torch.cat(differences)
    return dict(anchors=len(keys),joint_deg=float(e[:,:6].mean()),gap_mm=float(e[:,6].mean()),
                normalized_mae=float((e/ds.stats[ACTION]['std']).mean()))
def main():
    quick=sys.argv[1:]==['check']
    sweeps=1 if quick else int(sys.argv[1]) if len(sys.argv)>1 else 5
    target=OUT/('check' if quick else 'pilot')
    if not quick:
        assert (OUT/'verified.json').is_file() or 'SMOL_DATA' in os.environ
        assert not (target/'tuned.safetensors').exists(), 'Choose a fresh run directory to preserve weights'
    target.mkdir(exist_ok=True)
    cv2.setNumThreads(1)
    torch.set_num_threads(4)
    torch.manual_seed(SEED)
    torch.set_float32_matmul_precision('high')
    rng=np.random.default_rng(SEED)
    start=time.monotonic()
    print('DATA',DATA)
    ds=Bank(quick)
    print('SPLITS',len(ds.train),len(ds.val))
    basehash=hashlib.sha256((BASE/'model.safetensors').read_bytes()).hexdigest()
    assert basehash==(ROOT/'models/base.sha256').read_text().split()[0]
    p=build(256,'head',ds.stats)
    assert p.config.chunk_size==H
    learned={k:v for k,v in p.model.named_parameters() if v.requires_grad}
    vision=[v for k,v in learned.items() if '.connector.' in k]
    remaining=[v for k,v in learned.items() if '.connector.' not in k]
    assert vision and remaining
    reference=vision[0].detach().clone()
    a0=p.model.action_out_proj.weight.detach().clone()
    opt=torch.optim.AdamW([{'params':vision,'lr':1.e-5},{'params':remaining,'lr':6.e-5}],
                         betas=(.9,.95),weight_decay=1.e-10,fused=True)
    steps=sweeps*math.ceil(len(ds.keys(ds.train))/BATCH)
    warmup=min(24,steps//5)
    def rate(k):
        if k<warmup:return (k+1)/warmup
        return .10+.90*.5*(1.+math.cos(math.pi*(k-warmup)/(steps-warmup)))
    schedule=torch.optim.lr_scheduler.LambdaLR(opt,rate)
    val0=evaluate(p,ds,quick)
    print('BEFORE',val0)
    history=[]
    for epoch in range(sweeps):
        p.train()
        keys=ds.keys(ds.train,rng)
        train_time=time.monotonic()
        total=0.
        for j in range(0,len(keys),BATCH):
            b=ds.draw(keys[j:j+BATCH],True)
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device_type='cuda',dtype=torch.bfloat16):
                _,log=p(b)
                # LeRobot 0.3.4 returns unreduced flow losses. Exclude padding
                # on both time and action axes for the seven physical outputs.
                active=log['losses_after_forward'][:,:,:7]
                loss=active[~b['actions_id_pad']].mean()
            assert torch.isfinite(loss)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(list(learned.values()),10.,error_if_nonfinite=True)
            opt.step()
            schedule.step()
            total+=loss.item()*len(b[STATE])
        row=dict(sweep=epoch+1,windows=len(keys),steps=schedule.last_epoch,loss=total/len(keys),
                 train_seconds=round(time.monotonic()-train_time,2))
        history.append(row)
        write(target/'history.json',history)
        print('TRAIN',row)
    assert not torch.equal(vision[0],reference) and not torch.equal(a0,p.model.action_out_proj.weight)
    result=evaluate(p,ds,quick)
    print('AFTER',result)
    summary=dict(official='lerobot/smolvla_base',base_sha256=basehash,seed=SEED,version=version('lerobot'),
        torch=torch.__version__,transformers=version('transformers'),train_ids=ds.train,validation_ids=ds.val,
        inputs=CAM+[STATE,'task'],action_dim=7,chunk=H,batch=BATCH,precision='bf16 autocast',
        image_resolution=256,trainable=sum(w.numel() for w in learned.values()),vision_connector_changed=True,
        before=val0,after=result,updates=schedule.last_epoch,history=history,visual_backbone_frozen=True,
        peak_allocated_mib=torch.cuda.max_memory_allocated()//2**20,seconds=round(time.monotonic()-start,1),
        metric='Offline 50-step prediction on demonstration inputs. No action executed.')
    if not quick:
        save_file({k:w.detach().cpu().contiguous() for k,w in learned.items()},str(target/'tuned.safetensors'))
        assert load_file(str(target/'tuned.safetensors')).keys()==learned.keys()
        write(target/'normalization.json',{k:{n:v.tolist() for n,v in st.items()} for k,st in ds.stats.items()})
        summary['tuned_sha256']=hashlib.sha256((target/'tuned.safetensors').read_bytes()).hexdigest()
    write(target/'summary.json',summary)
    ds.io.shutdown()
    print('DONE',summary['updates'],summary['seconds'])
if __name__=='__main__':main()
