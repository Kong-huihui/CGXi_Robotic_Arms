"""Offline only. Compare pad midpoints at the same point in the closing motion."""
import json
import numpy as np
from pxr import Usd
from g6_clearance import Workcell
from training_cases import ROOT, DEST, selection, read

stage=Usd.Stage.Open(str(ROOT/'run/CGXi_single_right.usda'))
guard=Workcell(stage)
def positions(q):
    pt=np.array([[0.]*6+[.145],[*q[:6],q[6]*.001]])
    return guard.forward(guard.angles(pt))[1,[9,11],:3,3].mean(axis=0)*1000

def crossing(a):
    return int(np.flatnonzero(a[:,6]<95.)[0])

rows=[]
for i in selection('train'):
    d=DEST/f'episode_{i:03}'
    if not d.exists(): continue
    with np.load(ROOT/f'data/episode_{i:03}/signals.npz') as demo, np.load(d/'rollout.npz') as r:
        k,j=crossing(demo['action']),crossing(r['target'])
        ref=positions(demo['state'][k])
        actual=r['tips'][j]*1000.
        reconstructed=positions(r['state'][j,7:])
        diff=float(np.linalg.norm(actual-reconstructed))
        xy=float(np.linalg.norm((ref-actual)[:2]))
        out=dict(id=i,demo_step=k,rollout_step=j,earlier_s=(k-j)/20,
                 demo_xyz_mm=ref.tolist(),actual_xyz_mm=actual.tolist(),
                 measured_fk_disagreement_mm=diff,xy_difference_mm=xy,z_difference_mm=float(actual[2]-ref[2]))
        rows.append(out)
        print(i,k,j,round((k-j)/20,2),round(xy,2),round(out['z_difference_mm'],2),round(diff,3))
if len(rows)==10:
    (DEST/'closure_check.json').write_text(json.dumps(dict(threshold_mm=95.,rows=rows),allow_nan=False,indent=2)+'\n')
