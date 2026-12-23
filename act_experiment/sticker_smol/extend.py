"""Continue the completed six-epoch SmolVLA run in an isolated output folder."""
from pathlib import Path
from unittest.mock import patch
import math, os, shutil, statistics, sys, time
import cv2
import numpy as np
import torch
from safetensors.torch import load_file
import train
import validate_run
from model import ROOT, BASE, build, write
from train import SEED, Bank, OUT, read
from formal import TARGET as SOURCE, BS, LR, Frames, compare_rgb, flow, save_weights
from encode import MANIFEST, PATCHES, description, digest

DEST = OUT/'extension'
SEEDS = tuple(range(SEED + 1, SEED + 9))
LIMIT, PATIENCE, DELTA = 20, 4, .01
RAMP, PEAK, FLOOR = 300, .30, .05
METRICS = ('normalized_mae','joint_deg','gap_mm')

def scale(local, steps):
    # Start from the actual final LR of the previous schedule, then decay again.
    if local < RAMP:
        return FLOOR+(PEAK-FLOOR)*local/RAMP
    phase = (local-RAMP)/(steps-1-RAMP)
    return FLOOR+(PEAK-FLOOR)*(.5+.5*math.cos(math.pi*phase))

def validate(p,ds):
    results=[]
    for seed in SEEDS:
        # evaluate uses a private CUDA generator seeded by train.SEED + 1.
        with patch.object(train,'SEED',seed-1):
            result = train.evaluate(p,ds)
        assert result['anchors']==160 and all(math.isfinite(v) for v in result.values())
        results.append(dict(seed=seed,**result))
    return dict(anchors=160,replicates=len(results),per_seed=results,
                std={k:statistics.stdev(r[k] for r in results) for k in METRICS},
                **{k:statistics.mean(r[k] for r in results) for k in METRICS})

def score(row):
    return row['validation']['normalized_mae']

def stopping(rows):
    reference=rows[0]
    for row in rows[1:]:
        if score(row) <= (1-DELTA)*score(reference):
            reference=row
    return rows[-1]['epoch']-reference['epoch']

def file_at(epoch):
    return DEST/f'epoch_{epoch:02d}.safetensors'

def train_more(resume):
    tic=time.monotonic()
    source=read(SOURCE/'summary.json')
    assert source['updates']==5082 and source['best_epoch']==source['epochs']==6
    assert source['best_sha256']==source['last_sha256']==digest(SOURCE/'last.safetensors')
    assert not (DEST/'summary.json').exists(), 'This experiment is already complete'
    path=DEST/'resume.pt'
    if not resume: assert not path.exists(), 'Use resume to continue'
    ds=Bank(False)
    meta=read(MANIFEST)
    assert meta == dict(description(ds),cache_sha256=meta['cache_sha256'])
    assert ds.train==source['train_ids'] and ds.val==source['validation_ids']
    assert meta['base_sha256']==source['base_sha256'] and meta['dataset_sha256']==source['dataset_sha256']
    assert source['normalization_sha256']==digest(SOURCE/'normalization.json')
    assert read(SOURCE/'normalization.json')=={k:{n:v.tolist() for n,v in st.items()} for k,st in ds.stats.items()}
    print('VERIFY',meta['shape'],meta['cache_sha256'])
    assert digest(PATCHES)==meta['cache_sha256']
    p=build(source['image_resolution'],'head',ds.stats)
    learned={k:w for k,w in p.model.named_parameters() if w.requires_grad}
    img=[w for k,w in learned.items() if '.connector.' in k]
    act=[w for k,w in learned.items() if '.connector.' not in k]
    opt=torch.optim.AdamW([{'params':img,'lr':LR[0]},{'params':act,'lr':LR[1]}],
                           betas=(.9,.95),weight_decay=1.e-10,fused=True)
    ck=torch.load(path if resume else SOURCE/'resume.pt',map_location='cpu',weights_only=True)
    if not resume:
        original=load_file(str(SOURCE/'last.safetensors'))
        assert learned.keys()==ck['weights'].keys()==original.keys()
        assert all(torch.equal(v,original[k]) for k,v in ck['weights'].items())
        assert ck['history']==source['history'] and ck['schedule']['last_epoch']==source['updates']
        del original
    assert learned.keys()==ck['weights'].keys()
    p.model.load_state_dict({**p.model.state_dict(),**ck['weights']},strict=True)
    opt.load_state_dict(ck['opt'])
    updates=ck['history'][-1]['steps']
    assert len(opt.state)==len(learned) and {int(x['step']) for x in opt.state.values()}=={updates}
    assert tuple(g['initial_lr'] for g in opt.param_groups)==LR
    if not resume: assert [g['lr'] for g in opt.param_groups]==[x*FLOOR for x in LR]
    print('RESTORED',updates,len(opt.state),[g['lr'] for g in opt.param_groups])
    frames=Frames(ds,p,meta)
    assert frames.n==source['windows_per_epoch'] and BS==source['batch']
    steps_per=math.ceil(frames.n/BS)
    extra=(LIMIT-source['epochs'])*steps_per
    cfg=dict(parent_epoch=source['epochs'],parent_updates=source['updates'],parent_sha256=source['last_sha256'],
        base_sha256=source['base_sha256'],dataset_sha256=source['dataset_sha256'],
        normalization_sha256=source['normalization_sha256'],image_resolution=source['image_resolution'],
        trainable=source['trainable'],total=source['total'],batch=BS,windows_per_epoch=frames.n,
        train_ids=ds.train,validation_ids=ds.val,max_epoch=LIMIT,patience=PATIENCE,relative_min_delta=DELTA,
        validation_seeds=list(SEEDS),selection='minimum mean normalized MAE, including epoch 6',
        optimizer='AdamW continuation',ramp_updates=RAMP,peak_lr=[x*PEAK for x in LR],
        start_and_end_lr=[x*FLOOR for x in LR],decay='cosine',precision=source['precision'])
    if resume:
        assert cfg==read(DEST/'config.json')
        rows,elapsed=ck['history'],ck['elapsed']
    else:
        assert compare_rgb(ds,p,frames)<.001
        shutil.copyfile(SOURCE/'normalization.json',DEST/'normalization.json')
        write(DEST/'config.json',cfg)
        val=validate(p,ds)
        assert abs(val['per_seed'][0]['normalized_mae']-source['after']['normalized_mae'])<1.e-6
        rows=[dict(epoch=6,steps=updates,loss=source['history'][-1]['loss'],validation=val,
                   sha256=source['last_sha256'],stale=0)]
        elapsed=0.
        print('BASELINE', {k:val[k] for k in METRICS})
    write(DEST/'history.json',rows)
    torch.set_rng_state(ck['cpu_rng'])
    torch.cuda.set_rng_state(ck['cuda_rng'])
    del ck
    for epoch in range(rows[-1]['epoch']+1,LIMIT+1):
        if stopping(rows)>=PATIENCE: break
        p.train()
        order=np.random.default_rng(SEED+epoch).permutation(frames.n)
        assert np.array_equal(np.sort(order),np.arange(frames.n))
        check=[img[0],p.model.state_proj.weight,p.model.action_out_proj.weight]
        ref=[w.detach().clone() for w in check]
        tick=time.monotonic()
        total=0.
        for j in range(0,frames.n,BS):
            rates=[x*scale(updates-source['updates'],extra) for x in LR]
            for group,rate in zip(opt.param_groups,rates): group['lr']=rate
            batch=frames.sample(order[j:j+BS])
            opt.zero_grad(set_to_none=True)
            with torch.autocast('cuda',dtype=torch.bfloat16):
                losses=flow(p,batch)
                loss=(losses*batch[-1][:,:,None]).sum()/(7*batch[-1].sum())
            if not torch.isfinite(loss): raise FloatingPointError('Loss is not finite')
            loss.backward()
            torch.nn.utils.clip_grad_norm_(list(learned.values()),10.,error_if_nonfinite=True)
            opt.step()
            updates+=1
            done=j+len(batch[0])
            total+=loss.item()*len(batch[0])
            if j==0 or updates%100==0 or done==frames.n:
                status=dict(epoch=epoch,updates=updates,windows=done,loss=round(total/done,6),
                            lr=rates,seconds=round(time.monotonic()-tick,2))
                write(DEST/'progress.json',status)
                print('STEP',epoch,updates,done,status['loss'],round(rates[1],9),status['seconds'])
        assert updates==epoch*steps_per and done==frames.n
        assert all(not torch.equal(a,b) for a,b in zip(check,ref))
        train_seconds=time.monotonic()-tick
        val=validate(p,ds)
        row=dict(epoch=epoch,steps=updates,loss=total/done,validation=val,
                 train_seconds=round(train_seconds,2),lr_end=rates)
        if score(row)<min(map(score,rows)):
            row['sha256']=save_weights(file_at(epoch),learned)
        rows.append(row)
        row['stale']=stopping(rows)
        tmp=path.with_suffix('.tmp')
        torch.save(dict(weights=learned,opt=opt.state_dict(),history=rows,cpu_rng=torch.get_rng_state(),
                        cuda_rng=torch.cuda.get_rng_state(),elapsed=elapsed+time.monotonic()-tic),tmp)
        tmp.replace(path)
        write(DEST/'history.json',rows)
        print('VALIDATION',epoch,updates,'loss',round(row['loss'],6),{k:val[k] for k in METRICS},
              'best',min(rows,key=score)['epoch'],'patience',row['stale'])
    best=min(rows,key=score)
    best_src=SOURCE/'last.safetensors' if best['epoch']==6 else file_at(best['epoch'])
    assert digest(best_src)==best['sha256']
    tmp=DEST/'best.part'
    shutil.copyfile(best_src,tmp)
    tmp.replace(DEST/'best.safetensors')
    last_sha=save_weights(DEST/'last.safetensors',learned)
    assert digest(DEST/'best.safetensors')==best['sha256']
    summary=dict(cfg,updates=updates,new_updates=updates-source['updates'],epochs=rows[-1]['epoch'],
        best_epoch=best['epoch'],best_sha256=best['sha256'],last_sha256=last_sha,best=best['validation'],
        final=rows[-1]['validation'],baseline=rows[0]['validation'],seconds=round(elapsed+time.monotonic()-tic,2),
        peak_allocated_mib=torch.cuda.max_memory_allocated()//2**20,
        stop='patience' if stopping(rows)>=PATIENCE else 'epoch_limit',offline_only=True)
    write(DEST/'summary.json',summary)
    ds.io.shutdown()
    print('DONE',updates,summary['stop'],best['epoch'],score(best))

def restore(which='best'):
    with patch.object(validate_run,'TARGET',DEST):
        return validate_run.restore(which)

def verify():
    info=read(DEST/'summary.json')
    ds=Bank(False)
    assert ds.train==info['train_ids'] and ds.val==info['validation_ids']
    p=restore()
    val=validate(p,ds)
    for a,b in zip(val['per_seed'],info['best']['per_seed'],strict=True):
        assert a['seed']==b['seed'] and all(abs(a[k]-b[k])<1.e-5 for k in METRICS)
    print('RELOADED',info['best_epoch'],{k:val[k] for k in METRICS})
    dense=validate_run.dense(p,ds)
    assert dense['anchors']==3010 and dense['seed']==read(SOURCE/'reloaded.json')['dense']['seed']
    write(DEST/'reloaded.json',dict(best_sha256=info['best_sha256'],validation=val,dense=dense,offline_only=True))
    ds.io.shutdown()
    print('DENSE',dense['anchors'],dense['all'])

if __name__=='__main__':
    torch.set_num_threads(4)
    cv2.setNumThreads(1)
    torch.set_float32_matmul_precision('high')
    torch.manual_seed(SEED)
    if sys.argv[1:]==['verify']: verify()
    elif sys.argv[1:] in (['train'],['resume']): train_more(sys.argv[1]=='resume')
    else: raise SystemExit('Use extend.sh train, resume or verify')
