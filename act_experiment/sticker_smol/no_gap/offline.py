"""Compare both models on identical recorded inputs at the closed-loop replan interval."""
import json,subprocess,sys
import numpy as np
from training_cases import ROOT, selection, read

DEST=ROOT/'run/no_gap'

def metrics(err):
    return dict(n=len(err),joint_deg=float(err[:,:6].mean()),gap_mm=float(err[:,6].mean()))

def run():
    cfg=read(DEST/'summary.json')
    assert cfg['selected_sha256']==read(DEST/'reloaded.json')['selected_sha256']
    results=dict(weights=cfg['selected_sha256'],interval=10,horizon=10,offline=True)
    with subprocess.Popen([sys.executable,'-B','-u',str(ROOT/'no_gap/policy6.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        assert proc.stdout.readline().decode().strip()=='READY '+cfg['selected_sha256']
        for group in ['train','validation']:
            rows,err=[],[]
            for i in selection(group):
                path=ROOT/f'data/episode_{i:03}'
                case=read(path/'episode.json')
                assert case['split']==group and i in cfg[group+'_ids']
                proc.stdin.write(b'R'+case['task'].encode()+b'\n')
                imgs=np.load(path/'rgb.npy',mmap_mode='r')
                with np.load(path/'signals.npz') as sig:
                    states=sig['state'][:,:6]
                    ref=sig['action']
                assert states.shape==(301,6) and ref.shape==(301,7)
                chunks=[]
                for t in range(0,len(states),10):
                    proc.stdin.write(b'O'+states[t].astype('<f4').tobytes()+imgs[t].tobytes())
                    proc.stdin.flush()
                    pred=np.frombuffer(proc.stdout.read(50*7*4),dtype='<f4').reshape(50,7)
                    assert np.isfinite(pred).all()
                    chunks.append(pred[:10])
                model=np.concatenate(chunks,axis=0)[:len(ref)]
                diff=np.abs(model-ref)
                err.append(diff)
                rows.append(dict(id=i,**metrics(diff)))
            results[group]=dict(**metrics(np.concatenate(err)),per_episode=rows)
            print(group,metrics(np.concatenate(err)))
        proc.stdin.write(b'Q')
        proc.stdin.flush()
        assert proc.wait(timeout=20)==0
    (DEST/'matched_offline.json').write_text(json.dumps(results,indent=2,allow_nan=False)+'\n')
if __name__=='__main__':run()
