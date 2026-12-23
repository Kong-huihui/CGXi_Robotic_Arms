"""Compare training loss with action errors and outcomes across saved checkpoints."""
from pathlib import Path
import numpy as np
import json, csv
from statistics import mean

out=Path('../c6_nailong_20261218_4ep')
base=Path('../nailong_unseen_1218/val16077.npz')
ref=np.load(base)
assert np.ptp(ref['truth'][:,:,6],axis=0).max()==0
assert ref['ids'].tolist()==json.loads(Path('../c6_nailong_20261218/gr00t/data/validation/meta/source_ids.json').read_text())
rank={int(v['step']):v for v in csv.DictReader(Path('repeat/ranking.csv').open())}
items=[]
for step in [16077,20320,24562,28805,33047,37289,41532,45774,50016]:
    src=base if step==16077 else Path(f'val{step}.npz')
    if not src.exists():continue
    z=np.load(src)
    for k in ('state','truth','ids'):
        np.testing.assert_array_equal(z[k],ref[k])
    assert np.isfinite(z['pred']).all() and z['pred'].shape==(10,1444,7)
    csvfile=(Path('../c6_nailong_20261217_4ep') if step==16077 else out)/'metrics.csv'
    hist=[v for v in csv.DictReader(csvfile.open()) if int(v['step'])<=step]
    assert int(hist[-1]['step'])==step
    delta=z['pred']-z['truth']
    closure=delta[:,140:480]
    gap=closure[:,:,6]
    row=dict(step=step,train_mean20=mean(float(v['loss']) for v in hist[-20:]),train_mean100=mean(float(v['loss']) for v in hist[-100:]),
             arm_mae_deg=np.abs(delta[:,:,:6]).mean(),jaw_mae_mm=np.abs(delta[:,:,6]).mean(),
             close_arm_mae_deg=np.abs(closure[:,:,:6]).mean(),close_jaw_mae_mm=np.abs(gap).mean(),
             close_jaw_95_mm=np.percentile(abs(gap),95),close_jaw_bias_mm=gap.mean(),
             close_jaw_max_mm=np.abs(gap).max(),close_jaw_mae_12_16_mm=np.abs(delta[:,240:320,6]).mean(),
             val_below_90=sum((z['pred'][:,:600,6]<90).any(axis=1)),val_below_65=sum((z['pred'][:,:600,6]<65).any(axis=1)),
             held=rank.get(step,{}).get('held',''),placed=rank.get(step,{}).get('placed',''))
    items.append(row)
    print(step,*(round(float(x),5) if x!='' else '?' for x in list(row.values())[1:]))
with Path('loss_check.csv').open('w',newline='') as stream:
    w=csv.DictWriter(stream,fieldnames=items[0]);w.writeheader();w.writerows(items)
