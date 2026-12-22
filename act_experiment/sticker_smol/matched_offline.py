"""Use the same policy pipe on logged RGB and joints. No simulator commands."""
import os,subprocess,sys
import numpy as np
import json
from training_cases import ROOT, DEST, read, selection

def metrics(e):
    return dict(joint_deg=float(e[:,:6].mean()),gap_mm=float(e[:,6].mean()),n=len(e))

def main():
    cfg=read(ROOT/'run/extension/summary.json')
    results={'weights':cfg['best_sha256'],'interval':10,'horizon':10,'offline':True}
    with subprocess.Popen([sys.executable,'-B','-u',str(ROOT/'sim_policy.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        assert proc.stdout.readline().decode().strip()=='READY '+cfg['best_sha256']
        for group in ('train','validation'):
            rows=[]
            err=[]
            for i in selection(group):
                path=ROOT/f'data/episode_{i:03}'
                case=read(path/'episode.json')
                assert case['split']==group and i in cfg[group+'_ids']
                proc.stdin.write(b'R'+case['task'].encode()+b'\n')
                imgs=np.load(path/'rgb.npy',mmap_mode='r')
                with np.load(path/'signals.npz') as sig:
                    states=sig['state']
                    ref=sig['action']
                assert len(states)==len(imgs)==len(ref)==301
                chunks=[]
                for t in range(0,len(states),10):
                    proc.stdin.write(b'O'+states[t].astype('<f4').tobytes()+imgs[t].tobytes())
                    proc.stdin.flush()
                    pred=np.frombuffer(proc.stdout.read(50*7*4),dtype='<f4').reshape(50,7)
                    assert np.isfinite(pred).all()
                    chunks.append(pred[:10])
                model=np.concatenate(chunks,axis=0)[:len(ref)]
                diff=np.abs(model-ref)
                rows.append(dict(id=i,**metrics(diff)))
                err.append(diff)
                print(group,rows[-1])
            results[group]=dict(**metrics(np.concatenate(err)),per_episode=rows)
            print('MEAN',group,metrics(np.concatenate(err)))
        proc.stdin.write(b'Q')
        proc.stdin.flush()
        assert proc.wait(timeout=30)==0
    (DEST/'matched_offline.json').write_text(json.dumps(results,indent=2,allow_nan=False)+'\n')
if __name__=='__main__':main()
