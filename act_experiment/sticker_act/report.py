"""Save a portable, offline report of the ACT experiments and Isaac Sim camera views."""
import base64
import json
import hashlib
import cv2
import numpy as np
from safetensors import safe_open
from ranking import ROOT,OUT,PROBES,EARLY,read,folder,results,counts,rank,shortlist

def write(path,data):
    temp=path.with_suffix('.part')
    temp.write_text(data)
    temp.replace(path)

def encode(rgb):
    ok, buf=cv2.imencode('.jpg',cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR),[cv2.IMWRITE_JPEG_QUALITY,87])
    if not ok: raise RuntimeError('RGB encoding failed')
    return 'data:image/jpeg;base64,'+base64.b64encode(buf).decode()

def check_vision(path):
    parent=ROOT.parent/'vision_act/expanded/pretrained_model/model.safetensors'
    current=path/'pretrained_model/model.safetensors'
    tensors=read(OUT/'visual_gradients.json')
    sizes=changed=0
    with safe_open(parent,framework='np') as old,safe_open(current,framework='np') as new:
        for name,grad in tensors.items():
            key='model.'+name
            x=old.get_tensor(key)
            n=int(np.count_nonzero(new.get_tensor(key)!=x))
            assert n>0 and grad>0
            sizes+=x.size
            changed+=n
    return dict(trainable_tensors=len(tensors),weights=sizes,changed=changed)

def details(epoch,ids,photos):
    rows=results(epoch,ids)
    for item in rows:
        i=item['episode']
        key=f'episode_{i:03d}'
        meta=read(ROOT.parent/'sticker200/data'/key/'episode.json')
        assert meta['split']=='validation' and meta['case']['kind']==item['kind']
        item['initial_mm_deg']=meta['pose_mm_deg']
        item['final_pose_only']=bool(item['standing'] and item['stable'] and item['release']
                and item['foot_extent_mm']<=50 and item['center_distance_mm']<=50)
        item['times']=[0,9,16,24,35] if item['kind']=='standing' else [0,10,20,30,35]
        path=folder(epoch)/'simulation'/key/'rollout.npz'
        item['trace']=str(path.relative_to(OUT))
        with np.load(path) as trial:
            for label in ('state','predicted','applied'):
                assert trial[label].shape==(720,14) and np.isfinite(trial[label]).all()
            item['right_wrist_range_deg']=np.round(np.percentile(trial['state'][:,12],[0,100]),2).tolist()
            images=trial['images_1hz']
            assert images.shape==(36,3,160,256,3) and images.dtype==np.uint8
            photos[f'{epoch}_{i}']=[[encode(rgb) for rgb in images[t]] for t in item['times']]
    kinds=sorted({row['kind'] for row in rows})
    return dict(totals=counts(rows),final_pose_only=sum(r['final_pose_only'] for r in rows),
                by_pose={k:counts([r for r in rows if r['kind']==k]) for k in kinds},
                problems=dict(pick=sum(not r['lifted'] for r in rows),
                    transfer=sum(r['lifted'] and not r['handoff'] for r in rows),
                    place=sum(r['handoff'] and not r['success'] for r in rows)),episodes=rows)

def diagnostics(epochs):
    panels={}
    for i in PROBES:
        ep=f'episode_{i:03d}'
        path=ROOT.parent/'sticker200/data'/ep
        with np.load(path/'signals.npz') as ref:
            target=ref['action'][:,12]
        traces={}
        for e in epochs:
            with np.load(folder(e)/'simulation'/ep/'rollout.npz') as trial:
                measured=trial['state'][:,12]
            with np.load(folder(e)/'offline.npz') as offline:
                index=offline['ids'].tolist().index(i)
                a,b=offline['offsets'][index:index+2]
                imitation=offline['ensemble'][a:b,12]
            traces[e]=dict(offline_j6_mae=float(np.abs(imitation-target).mean()),
                           measured_j6_deg=measured[::5].round(3).tolist())
        panels[i]=dict(kind=read(path/'episode.json')['case']['kind'],traces=traces,
                       target=target[::5].round(3).tolist())
    base=OUT/'diagnostics'
    records=[]
    if (base/'feedback.json').exists():
        records=[r for r in read(base/'feedback.json')['rows']
                 if r['episode']==24 and r['time_s']==12 and r['epoch']==10 and 'demo_wrist_rgb' in r]
    fixed=[read(p) for p in sorted(base.glob('epoch_15_fixed_j6/*/ablation.json'))]
    fixed20=[read(p) for p in sorted(base.glob('epoch_20_fixed_j6/*/ablation.json'))]
    return dict(panels=panels,interval_s=.25,feedback=records,ablation=fixed,ablation20=fixed20)

def report():
    cfg=read(OUT/'settings.json')
    summary=read(OUT/'summary.json')
    ids=cfg['validation_ids']
    assert len(ids)==20 and len(cfg['train_ids'])==180 and not set(ids).intersection(cfg['train_ids'])
    assert summary['epochs']==cfg['epochs']==20
    assert read(OUT/'history.json')[-1]['updates']==cfg['target_updates']
    all_epochs=(*EARLY,20)
    finalists=[shortlist(),20]
    chosen=max(finalists,key=lambda e:rank(e,ids))
    checkpoints={}
    for e in all_epochs:
        path=folder(e)
        rows=results(e,PROBES)
        digest=hashlib.sha256((path/'pretrained_model/model.safetensors').read_bytes()).hexdigest()
        assert digest==rows[0]['model_sha256']
        checkpoints[e]=dict(offline=read(path/'validation.json')['ensemble'],probes=counts(rows),
                  probe_passed=[r['episode'] for r in rows if r['success']],sha256=digest,
                  vision=check_vision(path))
    photos={}
    full={e:details(e,ids,photos) for e in finalists}
    outcome=dict(recommended_epoch=chosen,recommended_model=f'epoch_{chosen:02d}/pretrained_model',
                 sha256=checkpoints[chosen]['sha256'],checkpoints=checkpoints,probe_ids=PROBES,finalists=finalists,
                 validation=full,selection='Maximize successes, 45mm successes, transfers, lifts, then minimize normalized error. Early shortlist on 6 starts, final comparison on all 20 validation starts.',
                 training=summary,diagnostics=diagnostics(all_epochs))
    content=(ROOT/'report.template').read_text().replace('@@DATA@@',json.dumps(outcome,allow_nan=False))
    content=content.replace('@@RGB@@',json.dumps(photos,separators=(',',':')))
    write(OUT/'report.html',content)
    write(OUT/'evaluation.json',json.dumps(outcome,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    for e,metrics in full.items():
        print('VALIDATION',e,metrics['totals'],metrics['problems'])
    print('RECOMMENDED',chosen,outcome['sha256'])

if __name__=='__main__':
    report()
