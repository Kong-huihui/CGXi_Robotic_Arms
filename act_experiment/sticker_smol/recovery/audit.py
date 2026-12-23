"""Validate captures, exclude the policy roll-in and build the train-only manifest."""
import sys,hashlib
import numpy as np
from design import EXP,CFG,ROOT,STARTS,read,write

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
    return h.hexdigest()

def audit(i):
    folder=EXP/'cases'/f'episode_{i:03}'
    m=read(folder/'episode.json')
    src=read(ROOT/'data'/folder.name/'episode.json')
    assert i==m['id'] and i in CFG['train_ids'] and i not in CFG['validation_ids']
    assert m['session'] and m['task']==src['task'] and m['kind']==src['kind']
    assert m['split']==src['split']=='train' and m['policy']==CFG['selected_sha256']
    assert [m[k] for k in ('control_hz','physics_hz','render_hz','grip_percent')]==[20,240,60,20]
    n,t=m['steps'],m['takeover']
    assert (t,m['perturb_deg']/1.5)==STARTS[i]
    assert m['physics_steps']==12*n and n-t==m['supervised_steps']==m['bridge']+244
    assert np.all(np.array(m['min_clearance_mm'])>[10,20]) and m['contact_table']==0
    img=np.load(folder/'rgb.npy',mmap_mode='r')
    assert img.shape==(n,2,160,256,3) and img.dtype==np.uint8
    assert np.ptp(img,axis=(2,3,4)).min()>15
    with np.load(folder/'signals.npz') as z:
        s,a=z['state'],z['action']
        assert s.shape==a.shape==(n,7) and np.isfinite(s).all() and np.isfinite(a).all()
        assert np.allclose(z['time_s'],np.arange(n)/20)
        assert np.array_equal(z['expert_mask'],np.arange(n)>=t)
        assert not z['touch'][:t+1].any() and np.allclose(s[t],m['observed'])
        assert z['policy_chunks'].shape==(t//10,50,7)
        expected=z['policy_chunks'][:,:10].reshape(-1,7).copy()
        u=np.arange(1,11)/10.
        expected[-10:,0]+=m['perturb_deg']*u*u*(3-2*u)
        assert np.allclose(expected,a[:t],atol=1e-5)
        assert abs(np.diff(np.vstack([m['pending'],a[t:]])[:,:6],axis=0)).max()<1.81
        if m['success']:
            assert m['held_lift_steps']>=4 and m['lift_mm']>55 and m['release'] and m['support']
            assert m['stable'] and m['center_error_mm']<=50 and not z['touch'][-10:].any()
    return dict(m,hashes={f:digest(folder/f) for f in ('episode.json','rgb.npy','signals.npz')})

def main():
    ids=[int(x) for x in sys.argv[1:]] or list(STARTS)
    rows=[audit(i) for i in ids]
    assert len(set(r['session'] for r in rows))==len(rows)
    keep=[r for r in rows if r['success']]
    print('AUDIT',len(keep),'/',len(rows),'passed, expert targets',sum(m['supervised_steps'] for m in keep))
    if len(sys.argv)==1:
        assert len(keep)>=10 and len(set(x['kind'] for x in keep))==5
        write(EXP/'results/manifest.json',dict(rows=rows,train=[m['id'] for m in keep],
              supervised=sum(m['supervised_steps'] for m in keep),policy=CFG['selected_sha256']))
if __name__=='__main__':main()
