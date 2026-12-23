"""Check all 24 rollouts per model and export comparable metrics and downsampled traces."""
import sys,json, csv,math,itertools
from pathlib import Path
import numpy as np

read=lambda p:json.loads(Path(p).read_text())
cases=read('layout.json')['cases']
models=read('../c6_nailong_20261217_4ep/half_epochs.json')['checkpoints']
base=Path('../c6_nailong_20261217')
training=list(csv.DictReader(Path('../c6_nailong_20261217_4ep/metrics.csv').open()))
assert all(int(a['step'])<int(b['step']) for a,b in zip(training,training[1:]))
seeds=[42,99]
old=[r for r in csv.DictReader((base/'simulation/beam_camera_100/poses.csv').open())]
valid=read(base/'gr00t/data/validation/meta/source_ids.json')
train=read(base/'gr00t/data/train/meta/source_ids.json')
assert len(cases)==12 and len(set((r['dx_mm'],r['inward_mm']) for r in cases))==12
assert {int(r['id']) for r in old}==set(range(1,101))==set(valid+train) and set(valid).isdisjoint(train)
for c in cases:
    assert abs(c['dx_mm'])<=40 and 0<=c['inward_mm']<=160 and abs(c['edge_deg'])<=15
    for group,ids in [('train',train),('validation',valid)]:
        dist=min(math.hypot(float(r['x_mm'])-c['x_mm'],float(r['y_mm'])-c['y_mm']) for r in old if int(r['id']) in ids)
        assert dist>7 and abs(dist-c['nearest_mm'][group])<1e-5
def write_table(name,rows):
    with Path(name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
def longest(mask):
    index=np.flatnonzero(np.diff(np.r_[0,mask.astype(int),0]))
    return int(max(index[1::2]-index[::2],default=0))
def median(seq):
    return round(float(np.median(seq)),3) if seq else None
all_records=[]; ranking=[]; first_frames=set(); hashes=set(); traces={}
for ck in models:
    step=ck['step']; rec=[]
    if not all(Path(f'm{step}_{seed}/run.json').exists() for seed in seeds):continue
    for seed in seeds:
        folder=Path(f'm{step}_{seed}')
        metadata=read(folder/'run.json')
        assert (metadata['step'],metadata['seed'],metadata['stride'])==(step,seed,16)
        assert len(metadata['hashes'])==91
        first_frames.add(metadata['hashes'][0])
        hashes.add(tuple(metadata['hashes']))
        d=dict(np.load(folder/'results.npz'))
        assert d['pred'].shape==(91,12,16,7) and d['state'].shape==(1564,12,7)
        assert d['pose'].shape==(4692,12,7) and d['log'].shape[:2]==(1564,12)
        assert all(np.isfinite(x).all() for k,x in d.items() if k!='links')
        pred=d['pred'].transpose(1,0,2,3).reshape(12,-1,7)[:,:1444].copy()
        pred[:,:,6]=np.clip(pred[:,:,6],.05,145)/1000
        np.testing.assert_allclose(pred,d['points'][:,1:1445],atol=1e-9,rtol=0)
        np.testing.assert_allclose(d['points'][:,1445:],np.repeat(pred[:,[-1]],120,axis=1),atol=1.e-9,rtol=0)
        metrics=read(folder/'summary.json')
        assert len(metrics)==12
        for j,(c,r) in enumerate(zip(cases,metrics)):
            assert c['id']==r['id']==j+1
            xy=d['pose'][:,j,:2]*1000
            np.testing.assert_allclose(xy[0],[c['x_mm'],c['y_mm']],atol=.2)
            # The 60 Hz replay saves before each step. Match it to the preceding 20 Hz record, taken after 12 physics ticks.
            origin=(d['initial'][j,:3,3]-d['shifts'][j])*1000
            np.testing.assert_allclose(d['pose'][3::3,j,:3]*1000, d['log'][:-1,j,:3]+origin,rtol=1.e-7,atol=.0001)
            np.testing.assert_allclose(d['log'][-1,j,:2]+origin[:2],[r['final_x_mm'],r['final_y_mm']],atol=.0051)
            log=d['log'][:,j]
            held=longest((log[:,2]>=15)&(log[:,5]>0)&(log[:,4]==0))>=5
            end=log[-1,:2]+[c['x_mm'],c['y_mm']]
            err=np.linalg.norm(end-[422,-335])
            placed=bool(held and abs(end[0]-422)<=77.5 and abs(end[1]+335)<=95 and log[-1,4] and not log[-1,6])
            precise=bool(placed and err<=5 and log[-1,3]<=2)
            assert held==r['held'] and abs(err-r['final_xy_error_mm'])<=.00051
            assert placed==r['center_on_paper_and_released'] and precise==r['within_5mm_2deg']
            bad=r['unexpected']
            kind='none'
            if bad:
                collider=bad[3]
                kind='link' if 'Swing' in collider else 'housing' if 'Housing' in collider else 'pad' if 'PadContact' in collider else 'other'
            drift=np.linalg.norm(d['pose'][-300:,j,:3]-d['pose'][-1,j,:3],axis=1).max()*1000
            row=dict(step=step,epoch=ck['epoch'],seed=seed,scene=j+1,dx_mm=c['dx_mm'],inward_mm=c['inward_mm'],head=c['head'],face=c['face'],edge_deg=c['edge_deg'],held=held,placed=placed,precise=precise,
                     error_mm=r['final_xy_error_mm'],rotation_deg=r['final_rotation_deg'],final_x=r['final_x_mm'],final_y=r['final_y_mm'],
                     height_mm=r['max_lift_mm'],held_s=r['longest_held_lift_s'],first_flag=kind,first_flag_s=round(bad[0]/240,3) if bad else None,
                     contact_path=bad[3] if bad else '',drift_mm=round(float(drift),3),end_on_table=r['final_table'],
                     travel_clips=int(np.count_nonzero(np.abs(pred[j,:,6]*1000-d['pred'][:,j,:,6].reshape(-1)[:1444])>1.e-3)))
            rec.append(row)
            # Poses in the log are POST-step. State is sampled PRE-step, so
            # align 0.5 s samples before downsampling, then include the final pose.
            # Last jaw measurement is 50 ms before termination (during the hold).
            start=d['pose'][0,j,:3].astype(float)*1000
            xyz=np.vstack([np.r_[start[:2],start[2]-origin[2]],log[:,:3]+np.r_[origin[:2],0.]])
            tr=np.c_[xyz,np.r_[d['state'][:,j,-1],d['state'][-1,j,-1]],np.r_[0,log[:,5]]]
            traces[f'{step}-{seed}-{j+1}']=np.round(tr[np.r_[0:1564:10,1564]],1).tolist()
    met=[r for r in rec if r['placed']]
    errors=[r['error_mm'] for r in met]
    both=sum(all(row['placed'] for row in rec if row['scene']==i) for i in range(1,13))
    stats=dict(step=step,epoch=ck['epoch'],placed=len(met),trials=len(rec),held=sum(r['held'] for r in rec),
               both=both,precise=sum(r['precise'] for r in rec),flags=sum(r['first_flag']!='none' for r in rec),clean_placed=sum(r['first_flag']=='none' for r in met),
               clean_precise=sum(r['precise'] and r['first_flag']=='none' for r in met),
               original4=sum(r['scene']<=4 for r in met),added8=sum(r['scene']>4 for r in met),
               seed42=sum(r['seed']==42 for r in met),seed99=sum(r['seed']==99 for r in met),
               median_success_mm=median(errors),mean_success_mm=round(float(np.mean(errors)),3) if errors else None,
               median_all_mm=median([r['error_mm'] for r in rec]),mean_all_mm=round(float(np.mean([r['error_mm'] for r in rec])),3))
    window=[r for r in training if int(r['step'])<=step][-20:]
    assert len(window)==20 and 0<=step-int(window[-1]['step'])<10
    stats.update(train_loss_last20=round(float(np.mean([float(r['loss']) for r in window])),6),
                 loss_start_step=int(window[0]['step']),loss_end_step=int(window[-1]['step']))
    ranking.append(stats)
    all_records.extend(rec)
if 'partial' not in sys.argv:assert len(ranking)==8
assert len(first_frames)==1 and len(hashes)==len(ranking)*2
ranking.sort(key=lambda r:(-r['placed'],-r['both'],-r['precise'],r['flags'],r['median_all_mm']))
for item in ranking:print(item)
write_table('ranking.csv',ranking)
write_table('results.csv',all_records)
summary=dict(cases=cases,models=ranking,records=all_records,traces=traces,prior=[[int(r['dx_mm']),int(r['inward_mm']),int(r['id']) in valid] for r in old])
Path('compare.json').write_text(json.dumps(summary,ensure_ascii=False,allow_nan=False,separators=(',',':')))

