"""Fixed-budget comparison against epoch 12. No gripper measurement enters the model."""
import math, sys, time
from pathlib import Path
from unittest.mock import patch
import cv2
import numpy as np
import torch
from safetensors.torch import load_file
import model, train, formal, extend, validate_run
from model import ROOT, BASE, CAM, STATE, ACTION, write
from train import read, SEED, OUT
from formal import BS, LR, Frames, flow, compare_rgb, save_weights
from encode import description, MANIFEST, PATCHES, digest

DEST = OUT/'no_gap'
BASELINE = OUT/'extension'
EPOCHS = 12
STEPS = 847

class SixStateBank(train.Bank):
    def __init__(self):
        super().__init__(False)
        for i,(s,a,text,images) in self.rows.items():
            assert s.shape==a.shape==(301,7)
            self.rows[i]=(s[:,:6].clone(),a,text,images)
        self.stats[STATE]={k:x[:6].clone() for k,x in self.stats[STATE].items()}

def policy(stats):
    # Same factory and initial weights, with the state shape set before building
    # LeRobot's normalization buffers. No modifications to the installed library.
    cls=model.SmolVLAPolicy
    def make(cfg,s):
        cfg.input_features[STATE]=model.PolicyFeature(model.FeatureType.STATE,(6,))
        return cls(cfg,s)
    assert stats[STATE]['mean'].numel()==6 and stats[ACTION]['mean'].numel()==7
    with patch.object(model,'SmolVLAPolicy',make):
        p=model.build(256,'head',stats)
    assert p.config.input_features[STATE].shape==(6,) and p.config.output_features[ACTION].shape==(7,)
    assert p.config.n_obs_steps==1 and p.config.chunk_size==50
    return p

def lr_scale(step):
    # Match the actual two stages of the reference run, including its restart.
    pivot=formal.EPOCHS*STEPS
    if step>=pivot:
        return extend.scale(step-pivot,(extend.LIMIT-formal.EPOCHS)*STEPS)
    if step<formal.WARMUP:return (step+1)/formal.WARMUP
    return .05+.95*.5*(1+math.cos(math.pi*(step-formal.WARMUP)/(pivot-formal.WARMUP)))

def run(resume):
    tic=time.monotonic()
    path=DEST/'resume.pt'
    assert not (DEST/'summary.json').exists()
    if not resume:assert not path.exists(), 'Use resume for a partial experiment'
    baseline=read(BASELINE/'summary.json')
    reference=read(BASELINE/'history.json')
    assert baseline['best_epoch']==EPOCHS and baseline['batch']==BS==32
    assert baseline['best_sha256']==digest(BASELINE/'best.safetensors')
    for row in reference:
        if 6<row['epoch']<=EPOCHS:
            assert [x*lr_scale(row['steps']-1) for x in LR]==row['lr_end']
    ds=SixStateBank()
    assert ds.train==baseline['train_ids'] and ds.val==baseline['validation_ids']
    meta=read(MANIFEST)
    assert meta==dict(description(ds),cache_sha256=meta['cache_sha256'])
    assert meta['base_sha256']==baseline['base_sha256'] and meta['dataset_sha256']==baseline['dataset_sha256']
    norm={k:{q:x.tolist() for q,x in st.items()} for k,st in ds.stats.items()}
    old=read(BASELINE/'normalization.json')
    assert norm[ACTION]==old[ACTION] and norm[STATE]=={q:x[:6] for q,x in old[STATE].items()}
    print('VERIFY_CACHE',meta['shape'],flush=True)
    assert digest(PATCHES)==meta['cache_sha256']
    p=policy(ds.stats)
    frames=Frames(ds,p,meta)
    assert frames.s.shape[0]==frames.n==27090 and math.ceil(frames.n/BS)==STEPS
    assert torch.count_nonzero(frames.s[:,6:])==0 and torch.count_nonzero(frames.a[:,6])>0
    mae=compare_rgb(ds,p,frames)
    learned={k:w for k,w in p.model.named_parameters() if w.requires_grad}
    img=[w for k,w in learned.items() if '.connector.' in k]
    act=[w for k,w in learned.items() if '.connector.' not in k]
    assert sum(w.numel() for w in learned.values())==baseline['trainable']
    opt=torch.optim.AdamW([{'params':img,'lr':LR[0]},{'params':act,'lr':LR[1]}],
                           betas=(.9,.95),weight_decay=1.e-10,fused=True)
    cfg=dict(official='lerobot/smolvla_base',seed=SEED,base_sha256=meta['base_sha256'],
        baseline_sha256=baseline['best_sha256'],dataset_sha256=meta['dataset_sha256'],
        train_ids=ds.train,validation_ids=ds.val,trainable=baseline['trainable'],total=baseline['total'],
        image_resolution=256,cameras=CAM,language='pose and instruction',state_dim=6,action_dim=7,
        state='right joints only',chunk=50,windows_per_epoch=frames.n,batch=BS,precision='bf16 autocast',
        epochs=EPOCHS,steps_per_epoch=STEPS,validation_seeds=list(extend.SEEDS),fixed_epoch=EPOCHS,
        schedule='Same as formal.py for 6 epochs, then extend.py schedule through epoch 12',
        rgb_cache_loss_mae=mae,model_input_gap=False)
    if resume:
        ck=torch.load(path,map_location='cpu',weights_only=True)
        assert cfg==read(DEST/'config.json') and set(ck['weights'])==set(learned)
        p.model.load_state_dict({**p.model.state_dict(),**ck['weights']},strict=True)
        opt.load_state_dict(ck['opt'])
        history=ck['history']
        elapsed=ck['elapsed']
        torch.set_rng_state(ck['cpu_rng'])
        torch.cuda.set_rng_state(ck['cuda_rng'])
        del ck
    else:
        write(DEST/'normalization.json',norm)
        write(DEST/'config.json',cfg)
        history=[]
        elapsed=0.
    updates=STEPS*len(history)
    print('START',updates,EPOCHS*STEPS,frames.s.shape,'PADDED_ZERO',frames.s[:,6:].count_nonzero().item())
    for epoch in range(len(history)+1,EPOCHS+1):
        p.train()
        order=np.random.default_rng(SEED+epoch).permutation(frames.n)
        assert np.array_equal(np.sort(order),np.arange(frames.n))
        total=0.
        probe=[img[0],p.model.state_proj.weight,p.model.action_out_proj.weight]
        previous=[x.detach().clone() for x in probe]
        start=time.monotonic()
        for j in range(0,frames.n,BS):
            rates=[lr*lr_scale(updates) for lr in LR]
            for group,rate in zip(opt.param_groups,rates):group['lr']=rate
            batch=frames.sample(order[j:j+BS])
            opt.zero_grad(set_to_none=True)
            with torch.autocast('cuda',dtype=torch.bfloat16):
                losses=flow(p,batch)
                loss=(losses*batch[-1][:,:,None]).sum()/(7*batch[-1].sum())
            if not torch.isfinite(loss):raise FloatingPointError('Loss not finite')
            loss.backward()
            if j==0:
                assert p.model.state_proj.weight.grad[:,6:].count_nonzero().item()==0
                assert p.model.action_out_proj.weight.grad[6].count_nonzero().item()>0
            torch.nn.utils.clip_grad_norm_(list(learned.values()),10.,error_if_nonfinite=True)
            opt.step()
            updates+=1
            done=j+len(batch[0])
            total+=loss.item()*len(batch[0])
            if updates%100==0 or done==frames.n or j==0:
                status=dict(epoch=epoch,updates=updates,windows=done,loss=round(total/done,6),
                            lr=rates,seconds=round(time.monotonic()-start,2))
                write(DEST/'progress.json',status)
                print('STEP',epoch,updates,done,status['loss'],status['seconds'])
        seconds=time.monotonic()-start
        assert updates==epoch*STEPS and all(not torch.equal(a,b) for a,b in zip(probe,previous))
        validation=extend.validate(p,ds) if epoch>=6 else train.evaluate(p,ds)
        row=dict(epoch=epoch,steps=updates,train_seconds=round(seconds,2),loss=total/done,lr_end=rates,validation=validation)
        if epoch>=6 and (epoch==6 or extend.score(row)<min(map(extend.score,history[5:])) or epoch==EPOCHS):
            row['sha256']=save_weights(DEST/f'epoch_{epoch:02d}.safetensors',learned)
        history.append(row)
        tmp=path.with_suffix('.tmp')
        torch.save(dict(weights=learned,opt=opt.state_dict(),history=history,cpu_rng=torch.get_rng_state(),
                        cuda_rng=torch.cuda.get_rng_state(),elapsed=elapsed+time.monotonic()-tic),tmp)
        tmp.replace(path)
        write(DEST/'history.json',history)
        print('VALIDATION',epoch,updates,'loss',round(row['loss'],6),{k:validation[k] for k in extend.METRICS})
    assert updates==10164
    ready=history[-1]
    best=min(history[5:],key=extend.score)
    summary=dict(cfg,updates=updates,trained_windows=EPOCHS*frames.n,
        selected_epoch=EPOCHS,selected_sha256=ready['sha256'],selected=ready['validation'],
        lowest_validation_epoch=best['epoch'],lowest_validation_sha256=best['sha256'],
        normalization_sha256=digest(DEST/'normalization.json'),seconds=round(elapsed+time.monotonic()-tic,2))
    write(DEST/'summary.json',summary)
    ds.io.shutdown()
    print('TRAIN_DONE',updates,summary['seconds'],summary['lowest_validation_epoch'])

def restore():
    cfg=read(DEST/'summary.json')
    assert cfg['state_dim']==6 and cfg['action_dim']==7 and cfg['selected_epoch']==12
    path=DEST/'epoch_12.safetensors'
    for f,k in [(path,'selected_sha256'),(DEST/'normalization.json','normalization_sha256'),(BASE/'model.safetensors','base_sha256')]:
        assert digest(f)==cfg[k]
    stats={k:{q:torch.tensor(x) for q,x in st.items()} for k,st in read(DEST/'normalization.json').items()}
    p=policy(stats)
    weights=load_file(str(path))
    assert set(weights)=={k for k,w in p.model.named_parameters() if w.requires_grad}
    p.model.load_state_dict({**p.model.state_dict(),**weights},strict=True)
    p.reset()
    return p.eval()

def verify():
    cfg=read(DEST/'summary.json')
    p=restore()
    ds=SixStateBank()
    val=extend.validate(p,ds)
    for a,b in zip(val['per_seed'],cfg['selected']['per_seed'],strict=True):
        assert a['seed']==b['seed'] and all(abs(a[k]-b[k])<1e-5 for k in extend.METRICS)
    print('RELOADED',{k:val[k] for k in extend.METRICS})
    dense=validate_run.dense(p,ds)
    assert dense['anchors']==3010
    write(DEST/'reloaded.json',dict(selected_sha256=cfg['selected_sha256'],validation=val,dense=dense))
    ds.io.shutdown()
    print('DENSE',dense['all'])

if __name__=='__main__':
    torch.set_num_threads(4)
    torch.set_float32_matmul_precision('high')
    cv2.setNumThreads(1)
    torch.manual_seed(SEED)
    if sys.argv[1:]==['verify']:verify()
    elif sys.argv[1:] in (['train'],['resume']):run(sys.argv[1]=='resume')
    else:raise SystemExit('Use no_gap/run.sh train, resume or verify')
