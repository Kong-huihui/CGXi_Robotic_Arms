"""One round of train-only interventions, matched against clean demonstrations."""
import math,sys,time
import numpy as np
import torch
from safetensors.torch import load_file
from ablate import restore as original_policy, SixStateBank
from formal import save_weights
from train import evaluate
from model import CAM,STATE,ACTION
from design import NORM,ROOT,EXP,PARENT,CFG,DEST,MODEL,STEPS,BS,STARTS,read,write
from audit import digest
SEED=2026121402
MANIFEST=EXP/'results/manifest.json'
WEIGHTS=DEST/'tuned.safetensors'

def parent_policy():
    p=original_policy()
    assert digest(PARENT/'tuned.safetensors')==CFG['selected_sha256']
    assert read(NORM/'summary.json')['selected_sha256']==CFG['parent_sha256']
    learned=load_file(str(PARENT/'tuned.safetensors'))
    assert set(learned)=={k for k,w in p.model.named_parameters() if w.requires_grad}
    p.model.load_state_dict({**p.model.state_dict(),**learned},strict=True)
    p.reset()
    return p

class Dataset:
    def __init__(self):
        m=read(MANIFEST)
        assert m['parent']==CFG['selected_sha256']
        self.cases={x['id']:x for x in m['rows'] if x['success']}
        self.ids=m['train']
        assert set(self.ids)==set(self.cases)==set(STARTS)
        self.data={}
        for i in CFG['train_ids']:
            self.add('original',i,ROOT/f'data/episode_{i:03}',0)
        prev=PARENT.parent
        assert digest(prev/'results/manifest.json')==CFG['manifest_sha256']
        old=read(prev/'results/manifest.json')
        self.prior=old['train']
        for r in old['rows']:
            if r['id'] in self.prior:
                self.add('prior',r['id'],prev/'cases'/("episode_%03d"%r['id']),r['takeover'])
        for i in self.ids:
            case=self.cases[i]
            path=EXP/'cases'/f'episode_{i:03}'
            assert case['source_id'] in CFG['train_ids']
            assert all(digest(path/f)==sig for f,sig in case['hashes'].items())
            if MODEL=='mixed':self.add('new',i,path,case['takeover'])
        self.random=np.random.default_rng(SEED)
        self.offsets=[]
    def add(self,rec,i,path,first):
        assert i not in CFG['validation_ids']
        meta=read(path/'episode.json')
        assert meta['id']==i and meta['split']=='train' and meta['success']
        rgb=np.load(path/'rgb.npy',mmap_mode='r')[first:]
        with np.load(path/'signals.npz') as d:
            if first:assert np.all(d['expert_mask'][first:]) and first==meta['takeover']
            state=d['state'][first:,:6].copy()
            action=d['action'][first:].copy()
        assert len(state)==len(action)==len(rgb) and action.shape[1]==7
        self.data[(rec,i)]=(rgb,state,action,meta['task'])
    def sample(self):
        r=self.random
        keys=[('original',int(i),int(r.integers(301))) for i in r.choice(CFG['train_ids'],BS-6)]
        for i in r.choice(self.prior,2,replace=False):
            keys.append(('prior',int(i),int(r.integers(len(self.data[('prior',int(i))][0])))))
        for j,i in enumerate(r.choice(self.ids,4,replace=False)):
            i=int(i)
            m=self.cases[i]
            # Three windows at the intervention and one through the entire suffix.
            # Pair every new window with the original expert for that exact position.
            t=int(r.integers(m['bridge']+8 if j<3 else m['supervised_steps']))
            teacher_t=m['join']+t-m['bridge']
            assert 0<=teacher_t<301
            self.offsets.append([i,t,m['source_id'],teacher_t])
            keys.append(('new',i,t) if MODEL=='mixed' else ('original',m['source_id'],teacher_t))
        rgb,q,a,mask,words=[],[],[],[],[]
        for flag,i,t in keys:
            x,s,u,task=self.data[(flag,i)]
            rgb.append(x[t]);q.append(s[t]);words.append(task)
            indices=np.arange(t,t+50)
            a.append(u[indices.clip(max=len(u)-1)])
            mask.append(indices>=len(u))
        def gpu(data):return torch.from_numpy(np.stack(data)).cuda()
        batch={STATE:gpu(q),ACTION:gpu(a),'task':words,'actions_id_pad':gpu(mask)}
        x=gpu(rgb).permute(1,0,4,2,3).float()/255.
        batch.update(dict(zip(CAM,x)))
        return batch

def train():
    assert not WEIGHTS.exists() and not (DEST/'summary.json').exists()
    ds=Dataset()
    p=parent_policy().train()
    params={k:v for k,v in p.model.named_parameters() if v.requires_grad}
    vision=[v for k,v in params.items() if '.connector.' in k]
    other=[v for k,v in params.items() if '.connector.' not in k]
    assert sum(v.numel() for v in params.values())==read(NORM/'summary.json')['trainable']
    rates=[1.6e-6,1.e-5]
    opt=torch.optim.AdamW([{'params':vision},{'params':other}],betas=(.9,.95),weight_decay=1e-10,fused=True)
    probe=[vision[0],p.model.action_out_proj.weight]
    orig=[w.detach().clone() for w in probe]
    losses=[]
    tic=time.monotonic()
    for step in range(STEPS):
        b=ds.sample()
        assert b[STATE].shape==(BS,6) and b[ACTION].shape==(BS,50,7)
        scale=(step+1)/40 if step<40 else .1+.45*(1+math.cos(math.pi*(step-40)/(STEPS-41)))
        for g,lr in zip(opt.param_groups,rates):g['lr']=lr*scale
        opt.zero_grad(set_to_none=True)
        with torch.autocast('cuda',dtype=torch.bfloat16):
            _,log=p(b)
            error=log['losses_after_forward'][:,:,:7]
            loss=error[~b['actions_id_pad']].mean()
        assert torch.isfinite(loss)
        loss.backward()
        if not step:
            assert p.model.state_proj.weight.grad[:,6:].count_nonzero().item()==0
            assert p.model.action_out_proj.weight.grad[6].count_nonzero().item()>0
        torch.nn.utils.clip_grad_norm_(list(params.values()),10.,error_if_nonfinite=True)
        opt.step()
        losses.append(float(loss.item()))
        if step==0 or (step+1)%50==0:
            print('UPDATE',MODEL,step+1,round(float(np.mean(losses[-50:])),6),round(time.monotonic()-tic,1))
    assert all(not torch.equal(x,y) for x,y in zip(probe,orig))
    sig=save_weights(WEIGHTS,params)
    write(DEST/'sampling.json',ds.offsets)
    write(DEST/'loss.json',losses)
    # selected_epoch denotes the parent checkpoint for the shared rollout protocol.
    meta=dict(model=MODEL,selected_epoch=CFG['selected_epoch'],parent_sha256=CFG['selected_sha256'],
        selected_sha256=sig,extra_updates=STEPS,bs=BS,seed=SEED,optimizer='fresh AdamW',peak_lr=rates,
        train_ids=CFG['train_ids'],validation_ids=CFG['validation_ids'],normalization_sha256=CFG['normalization_sha256'],
        manifest_sha256=digest(MANIFEST),sampling_sha256=digest(DEST/'sampling.json'),
        prior_recovery_anchors=2*STEPS,parent_updates=CFG['extra_updates'],extra_recovery_anchors=4*STEPS if MODEL=='mixed' else 0,seconds=time.monotonic()-tic)
    write(DEST/'summary.json',meta)
    print('TRAINED',MODEL,sig,round(meta['seconds'],1))

def restore():
    meta=read(DEST/'summary.json')
    assert meta['parent_sha256']==CFG['selected_sha256'] and meta['model']==MODEL
    assert meta['selected_sha256']==digest(WEIGHTS)
    assert meta['normalization_sha256']==digest(NORM/'normalization.json')
    p=parent_policy()
    w=load_file(str(WEIGHTS))
    assert set(w)=={k for k,v in p.model.named_parameters() if v.requires_grad}
    p.model.load_state_dict({**p.model.state_dict(),**w},strict=True)
    p.reset()
    return p.eval()

def verify():
    p=restore()
    ds=SixStateBank()
    metrics=evaluate(p,ds)
    ds.io.shutdown()
    assert metrics['anchors']==160 and all(np.isfinite(x) for x in metrics.values())
    write(DEST/'verified.json',dict(sha256=digest(WEIGHTS),validation=metrics))
    print('VERIFY',MODEL,metrics)

if __name__=='__main__':
    torch.set_num_threads(4)
    torch.set_float32_matmul_precision('high')
    torch.manual_seed(SEED)
    if sys.argv[1:]==['train']:train()
    elif sys.argv[1:]==['verify']:verify()
    else:raise ValueError('Use run.sh train or verify')
