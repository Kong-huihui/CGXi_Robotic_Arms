"""Standing interventions and fixed experiment metadata. Episode IDs here are local."""
import os,json
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
EXP=ROOT/'run/standing'
PARENT=ROOT/'run/recovery/mixed'
NORM=ROOT/'run/no_gap'
def read(p):return json.loads(p.read_text())
def write(p,d):
    t=p.with_suffix('.part')
    t.write_text(json.dumps(d,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
    t.replace(p)
CFG=read(PARENT/'summary.json')
MODEL=os.environ.get('REC_MODEL','mixed')
DEST=EXP/MODEL
assert MODEL in ('mixed','control')
assert CFG['selected_sha256']==read(PARENT/'verified.json')['sha256']
assert not set(CFG['train_ids']) & set(CFG['validation_ids'])
BS=16
STEPS=600
CATEGORIES=['height','lateral','early','delay']
TRAIN=[i for i in CFG['train_ids'] if i%5==0]
assert len(TRAIN)==18
order=np.random.default_rng(421214).permutation(TRAIN).tolist()
def case(i):
    assert 100<=i<150
    j=i-100
    kind=CATEGORIES[max(0,j//10-1)]
    # Keep all 18 standing training positions in the new set. No validation positions.
    orig=order[j%len(order)]
    meta=read(ROOT/f'data/episode_{orig:03}/episode.json')
    assert meta['id']==orig and meta['split']=='train' and meta['kind']=='standing' and meta['success']
    r=j%10
    if kind=='height':
        z=float(np.linspace(10.5,39.5,20)[(j*7)%20])
        xy=np.zeros(2)
        gap=float([72,89,105,120,136][j%5])
    elif kind=='lateral':
        radius=float(np.linspace(10.5,29.5,10)[(r*3)%10])
        xy=radius*np.array([np.cos(r*np.pi/5),np.sin(r*np.pi/5)])
        z=4.
        gap=137.
    elif kind=='early':
        xy=np.zeros(2)
        z=float(62+2*r)
        gap=float(34+2*(r%4))
    else:
        xy=np.zeros(2)
        z=0.
        gap=float(81+5*r)
    return meta,dict(id=i,source_id=orig,scenario=kind,target_mm=[*xy.tolist(),z],
                     target_gap_mm=gap,hold_steps=(12+2*r if kind=='delay' else 5))
STARTS=list(range(100,150))
