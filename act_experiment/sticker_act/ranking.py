"""Select on physical rollouts. Only compare checkpoints run on the same episodes."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent
OUT = ROOT/'run'
PROBES = (10,24,25,56,57,58)
EARLY = (5,10,15)
STAGES = ('lifted','handoff','success','strict_success')

def read(path):
    return json.loads(path.read_text())

def folder(epoch):
    return OUT / f'epoch_{epoch:02d}'

def results(epoch, ids):
    fs=folder(epoch)
    digest=(fs/'weights.sha256').read_text().splitlines()
    key=next(s.split()[0] for s in digest if s.endswith('model.safetensors'))
    rows=[]
    for idx in ids:
        item=read(fs/f'simulation/episode_{idx:03d}/score.json')
        assert item['episode']==idx and item['steps']==720 and item['model_sha256']==key
        assert not item['success'] or all(item[t] for t in ('lifted','handoff','standing',
            'stable','release','support_after_handoff'))
        rows.append(item)
    return rows

def counts(rows):
    return dict(n=len(rows),**{k:sum(r[k] for r in rows) for k in STAGES})

def rank(epoch,ids):
    s=counts(results(epoch,ids))
    metric=read(folder(epoch)/'validation.json')['ensemble']['norm_mae']
    return (s['success'],s['strict_success'],s['handoff'],s['lifted'],-metric)

def shortlist():
    return max(EARLY,key=lambda e:rank(e,PROBES))

if __name__=='__main__':
    print(shortlist())
