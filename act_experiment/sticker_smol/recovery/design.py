"""Pre-specified train-only intervention starts. No targets are determined from validation."""
from pathlib import Path
import json,os
ROOT=Path(__file__).resolve().parents[1]
EXP=ROOT/'run/recovery'
PARENT=ROOT/'run/no_gap'
MODEL=os.environ.get('REC_MODEL','mixed')
DEST=EXP/MODEL
def read(p):return json.loads(p.read_text())
def write(p,d):
    tmp=p.with_suffix('.part')
    tmp.write_text(json.dumps(d,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
    tmp.replace(p)
STARTS={**dict.fromkeys([30,41,27,8,4,90,92,73,94],(60,0)),
        6:(50,0),61:(40,1),**dict.fromkeys([0,2,3,9],(50,1)),**dict.fromkeys([50,51,52,53,54],(50,-1))}
CFG=read(PARENT/'summary.json')
assert len(STARTS)==20 and set(STARTS)<=set(CFG['train_ids'])
assert not set(STARTS).intersection(CFG['validation_ids'])
assert MODEL in ['mixed','control']
DURATION=360
STEPS=500
BS=16
