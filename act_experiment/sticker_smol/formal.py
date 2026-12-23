"""Full-frame fine-tuning. No simulator, action execution or hardware IO."""
import math
import sys
import time
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch
import cv2
import numpy as np
import torch
from safetensors.torch import save_file, load_file
from model import STATE, ACTION, CAM, ROOT, BASE, build, write
from train import Bank, OUT, SEED, H, evaluate, read
from encode import description, digest, MANIFEST, PATCHES

TARGET = OUT/'formal'
EPOCHS, BS, LENGTH = 6, 32, 301
WARMUP = 200
LR = (8.e-6, 5.e-5)

class Frames:
    def __init__(self, ds, p, meta):
        self.x = np.memmap(PATCHES, dtype=np.uint16, mode='r', shape=tuple(meta['shape']))
        self.n = len(self.x)
        self.keys = [(i,t) for i in ds.train for t in range(LENGTH)]
        assert len(self.keys) == self.n
        states = torch.cat([ds.rows[i][0] for i in ds.train]).cuda()
        actions = torch.cat([ds.rows[i][1] for i in ds.train]).cuda()
        self.s = p.prepare_state(p.normalize_inputs({STATE:states}))
        self.a = p.prepare_action(p.normalize_targets({ACTION:actions}))
        self.tokens,self.masks = p.prepare_language({
            STATE:states[::LENGTH], 'task':[ds.rows[i][2] for i in ds.train]})
        self.horizon = torch.arange(H,device='cuda')[None,:]
        assert self.tokens.shape[0] == len(ds.train)

    def sample(self, idx):
        # Each frame once. End padding repeats the last command, never crossing episodes.
        f = torch.from_numpy(self.x[idx]).view(torch.bfloat16).cuda()
        ii = torch.as_tensor(idx, device='cuda')
        episode = ii // LENGTH
        t = ii[:,None] % LENGTH + self.horizon
        a = self.a[episode[:,None]*LENGTH+t.clamp_max(LENGTH-1)]
        return (f,self.s[ii],a,self.tokens[episode],self.masks[episode],t<LENGTH)

def flow(p, sample, noise=None, time_=None):
    f, s, a, tokens, masks, valid = sample
    # Use the original connector (including its pixel shuffle) at every step.
    # Only this instance, only for this call. Validation uses the full RGB path.
    vlm = p.model.vlm_with_expert
    connector = vlm.get_vlm_model().connector
    visible = torch.ones(len(f),dtype=torch.bool,device=f.device)
    with patch.object(vlm,'embed_image',new=lambda x:connector(x)):
        losses = p.model.forward(f.unbind(1),[visible,visible],tokens,masks,s,a,noise,time_)
    return losses[:,:,:7]

@torch.no_grad()
def compare_rgb(ds,p,frames):
    # Match two camera paths, text, state, masking, action alignment and loss on the same noise.
    p.eval()
    idx = np.linspace(0,frames.n-1,BS).astype(np.int64)
    sample = frames.sample(idx)
    raw = ds.draw([frames.keys[j] for j in idx],False)
    assert torch.equal(sample[-1],~raw['actions_id_pad'])
    noise = torch.randn_like(sample[2])
    t = torch.linspace(.05,.95,BS,device='cuda')
    with torch.autocast('cuda',dtype=torch.bfloat16):
        ref = p(raw,noise=noise,time=t)[1]['losses_after_forward'][:,:,:7]
        fast = flow(p,sample,noise,t)
    mae = (ref-fast).abs().mean().item()
    print('RGB_EQUIVALENCE',mae)
    assert math.isfinite(mae) and mae<0.001, 'Frozen feature path diverges from RGB'
    return mae

def save_weights(dst,learned):
    tmp = dst.with_suffix('.part')
    save_file({k:w.detach().cpu().contiguous() for k,w in learned.items()}, str(tmp))
    assert load_file(str(tmp)).keys()==learned.keys()
    tmp.replace(dst)
    return digest(dst)

def main():
    cv2.setNumThreads(1)
    torch.set_num_threads(4)
    torch.manual_seed(SEED)
    torch.set_float32_matmul_precision('high')
    start = time.monotonic()
    args = sys.argv[1:]
    assert args in ([],['resume'])
    resume = bool(args)
    assert not (TARGET/'summary.json').exists(), 'Completed run, refusing to overwrite'
    if not resume:
        assert not (TARGET/'history.json').exists(), 'Use formal resume for an unfinished run'
    ds = Bank(False)
    meta = read(MANIFEST)
    assert meta == dict(description(ds),cache_sha256=meta['cache_sha256'])
    assert meta['base_sha256']==(ROOT/'models/base.sha256').read_text().split()[0]
    print('VERIFYING',meta['shape'])
    assert digest(PATCHES)==meta['cache_sha256']
    p = build(256,'head',ds.stats)
    assert p.config.chunk_size == H
    frames = Frames(ds,p,meta)
    mae = compare_rgb(ds,p,frames)
    learned = {k:v for k,v in p.model.named_parameters() if v.requires_grad}
    img = [w for k,w in learned.items() if '.connector.' in k]
    act = [w for k,w in learned.items() if '.connector.' not in k]
    assert img and act
    check = [img[0],p.model.action_out_proj.weight,p.model.state_proj.weight]
    reference = [w.detach().clone() for w in check]
    opt = torch.optim.AdamW([{'params':img,'lr':LR[0]},{'params':act,'lr':LR[1]}],
                           betas=(.9,.95),weight_decay=1.e-10,fused=True)
    steps = EPOCHS*math.ceil(frames.n/BS)
    def factor(k):
        if k<WARMUP: return (k+1)/WARMUP
        return .05+.95*.5*(1.+math.cos(math.pi*(k-WARMUP)/(steps-WARMUP)))
    schedule = torch.optim.lr_scheduler.LambdaLR(opt,factor)
    TARGET.mkdir(exist_ok=True)
    normal = {k:{n:v.tolist() for n,v in st.items()} for k,st in ds.stats.items()}
    write(TARGET/'normalization.json',normal)
    config = dict(official='lerobot/smolvla_base', base_sha256=meta['base_sha256'],seed=SEED,
        dataset_sha256=meta['dataset_sha256'], train_ids=ds.train,validation_ids=ds.val,
        inputs=CAM+[STATE,'task'],action_dim=7,chunk=H,trainable=sum(x.numel() for x in learned.values()),
        total=sum(w.numel() for w in p.model.parameters()),precision='bf16 autocast',image_resolution=256,
        version=version('lerobot'),torch=torch.__version__,transformers=version('transformers'),
        visual_backbone_frozen=True,language_backbone_frozen=True,connector_trainable=True,
        windows_per_epoch=frames.n,epochs=EPOCHS,batch=BS,planned_updates=steps,anchor_stride=1,
        lr_connector=LR[0],lr_other=LR[1],warmup=WARMUP,decay='cosine to 5%',clip_norm=10.,
        rgb_cache_loss_mae=mae,normalization_sha256=digest(TARGET/'normalization.json'),
        selection='minimum fixed validation normalized MAE',metric='Offline only, 160 anchors, 50 actions, no actuation')
    path = TARGET/'resume.pt'
    if resume:
        assert read(TARGET/'config.json')==config
        ck = torch.load(path,map_location='cpu',weights_only=True)
        p.model.load_state_dict(dict(p.model.state_dict(),**ck['weights']),strict=True)
        opt.load_state_dict(ck['opt'])
        schedule.load_state_dict(ck['schedule'])
        history,before,elapsed = ck['history'],ck['before'],ck['elapsed']
        torch.set_rng_state(ck['cpu_rng'])
        torch.cuda.set_rng_state(ck['cuda_rng'])
        del ck
    else:
        write(TARGET/'config.json',config)
        history,elapsed = [],0.
        before = evaluate(p,ds)
    print('START',len(history),steps,config['trainable'],before)
    for epoch in range(len(history)+1,EPOCHS+1):
        p.train()
        order = np.random.default_rng(SEED+epoch).permutation(frames.n)
        assert np.array_equal(np.sort(order),np.arange(frames.n))
        total = 0.
        tick = time.monotonic()
        for j in range(0,frames.n,BS):
            batch = frames.sample(order[j:j+BS])
            opt.zero_grad(set_to_none=True)
            with torch.autocast('cuda',dtype=torch.bfloat16):
                losses = flow(p,batch)
                loss = (losses*batch[-1][:,:,None]).sum()/(7*batch[-1].sum())
            if not torch.isfinite(loss): raise FloatingPointError('Nonfinite training loss')
            loss.backward()
            torch.nn.utils.clip_grad_norm_(list(learned.values()),10.,error_if_nonfinite=True)
            opt.step()
            schedule.step()
            done = j+len(batch[0])
            total += loss.item()*len(batch[0])
            if schedule.last_epoch%100==0 or done==frames.n or j==0:
                status = dict(epoch=epoch,windows=done,updates=schedule.last_epoch,planned=steps,
                              loss=round(total/done,6),seconds=round(time.monotonic()-tick,2))
                write(TARGET/'progress.json',status)
                print('STEP',status)
        sec = time.monotonic()-tick
        assert all(not torch.equal(a,b) for a,b in zip(check,reference))
        val = evaluate(p,ds)
        improved = not history or val['normalized_mae'] < min(x['validation']['normalized_mae'] for x in history)
        if improved:
            sha = save_weights(TARGET/'best.safetensors',learned)
        row = dict(epoch=epoch,windows=done,steps=schedule.last_epoch,loss=total/done,train_seconds=round(sec,3),
                   validation=val,best_sha256=sha if improved else history[-1]['best_sha256'])
        history.append(row)
        print('VALIDATION',row)
        tmp = path.with_suffix('.tmp')
        torch.save(dict(weights=learned,opt=opt.state_dict(),schedule=schedule.state_dict(),history=history,
                        cpu_rng=torch.get_rng_state(),cuda_rng=torch.cuda.get_rng_state(),before=before,
                        elapsed=elapsed+time.monotonic()-start),tmp)
        tmp.replace(path)
        write(TARGET/'history.json',history)
    assert schedule.last_epoch == steps == 5082
    final_sha = save_weights(TARGET/'last.safetensors',learned)
    best = min(history,key=lambda x:x['validation']['normalized_mae'])
    assert digest(TARGET/'best.safetensors')==best['best_sha256']
    summary = dict(config,updates=steps,windows_seen=frames.n*EPOCHS,history=history,before=before,
        best_epoch=best['epoch'],best=best['validation'],best_sha256=best['best_sha256'],
        last_sha256=final_sha,after=history[-1]['validation'],seconds=round(elapsed+time.monotonic()-start,2),
        peak_allocated_mib=torch.cuda.max_memory_allocated()//2**20,
        vision_connector_changed=True,action_projection_changed=True,state_projection_changed=True)
    write(TARGET/'summary.json',summary)
    ds.io.shutdown()
    print('DONE',steps,summary['seconds'],summary['best_epoch'],summary['best'])

if __name__=='__main__': main()
