"""Inspect the first 30 seconds of planned and achieved jaw positions, without changing scoring."""
import json, csv
from pathlib import Path
import numpy as np
from scipy.spatial.transform import Rotation

offsets=np.array(json.loads(Path('../nailong_rank_1218/tip_offsets.json').read_text()))[:,:3]
rows=[]
for group in ('repeat','fresh'):
    for step in (16077,20320,24562,28805,33047,37289,41532,45774,50016):
        subset=[]
        if not all(Path(f'{group}/m{step}_{seed}/run.json').exists() for seed in (42,99)):continue
        for seed in (42,99):
            folder=Path(f'{group}/m{step}_{seed}')
            scores=json.loads((folder/'summary.json').read_text())
            with np.load(folder/'results.npz') as z:
                idx=[list(z['links']).index('RightArm/AG105_'+s+'Pad') for s in ('Left','Right')]
                arm=z['arm'][:1800:3,:,:,:][:,:,idx]
                gap=z['state'][:600,:,6]
                target=z['points'][:,1:601,6].T*1000
                q=arm[:,:,:,3:]
                world=arm[:,:,:,:3]+Rotation.from_quat(q.reshape(-1,4)).apply(np.tile(offsets,(600*12,1))).reshape(600,12,2,3)
                xyz=world.mean(axis=2)*1000
                np.testing.assert_allclose((np.linalg.norm(arm[:,:,0,:3]-arm[:,:,1,:3],axis=2)-.015)*1000,gap,atol=.002)
                for j,r in enumerate(scores):
                    ix=np.flatnonzero(gap[:,j]<90)
                    cross=int(ix[0]) if len(ix) else None
                    subset.append(dict(group=group,step=step,seed=seed,scene=r['id'],held=r['held'],placed=r['center_on_paper_and_released'],
                         min_cmd_mm=round(float(target[:,j].min()),3),min_measured_mm=round(float(gap[:,j].min()),3),
                         first_below_90_s=None if cross is None else cross/20,
                         tip_z_at_90_mm=None if cross is None else round(float(xyz[cross,j,2]),3),
                         min_tip_z_mm=round(float(xyz[:,j,2].min()),3),longest_both_s=r['longest_both_s'],
                         first_contact_flag=r['unexpected'][3].split('/')[-1] if r['unexpected'] else 'none'))
        rows.extend(subset)
        print(group,step, 'under90 cmd/measured/first_link',*[sum(r[k]<90 for r in subset) for k in ('min_cmd_mm','min_measured_mm')],sum(r['first_contact_flag']=='LinkCollision' for r in subset),
              'median cmd/measured/lowest Z/longest both',*[round(np.median([r[k] for r in subset]),2).item() for k in ('min_cmd_mm','min_measured_mm','min_tip_z_mm','longest_both_s')])
with Path('grasp.csv').open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
