"""Validate all four supervised interventions and mask out every induced error."""
import sys,hashlib,collections
import numpy as np
from geometry import relative
from design import EXP,CFG,ROOT,STARTS,TRAIN,case,read,write

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
    return h.hexdigest()

def audit(i):
    folder=EXP/'cases'/f'episode_{i:03}'
    m=read(folder/'episode.json')
    src,spec=case(i)
    assert all(m[k]==v for k,v in spec.items())
    assert m['session'] and m['task']==src['task'] and m['kind']==src['kind']=='standing'
    assert m['split']==src['split']=='train' and src['id'] in TRAIN
    assert [m[k] for k in ('control_hz','physics_hz','render_hz','grip_percent')]==[20,240,60,20]
    n,t=m['steps'],m['takeover']
    assert m['physics_steps']==12*n and n-t==m['supervised_steps']==m['bridge']+300-m['join']
    assert np.all(np.array(m['min_clearance_mm'])>[10,20]) and m['contact_table']==0
    img=np.load(folder/'rgb.npy',mmap_mode='r')
    assert img.shape==(n,2,160,256,3) and img.dtype==np.uint8
    assert np.ptp(img,axis=(2,3,4)).min()>15
    with np.load(folder/'signals.npz') as z:
        s,a=z['state'],z['action']
        assert s.shape==a.shape==(n,7) and all(np.isfinite(z[k]).all() for k in z.files)
        assert np.allclose(z['time_s'],np.arange(n)/20)
        assert np.array_equal(z['expert_mask'],np.arange(n)>=t)
        assert not z['touch'][:t+1].any() and abs(s[t,6]-m['gap_at_takeover'])<.01
        assert np.max(abs(np.diff(a[:,:6],axis=0)))<1.81
        err=np.asarray(m['actual_offset_mm'])
        np.testing.assert_allclose(relative(s[t],z["tips"][t],z["pose"][t]),err,atol=.001)
        assert np.linalg.norm(err-m['target_mm'])<1.
        if m['scenario']=='height':assert 10<=err[2]<=40
        if m['scenario']=='lateral':assert 10<=np.linalg.norm(err[:2])<=30
        if m['scenario']=='early':assert s[t,6]<44 and s[t:t+m['bridge'],6].max()>140 and err[2]>55
        if m['scenario']=='delay':
            assert np.linalg.norm(err)<1. and s[t,6]>78 and m['hold_steps']>=12
            assert np.ptp(z['tips'][t-m['hold_steps']+3:t+1],axis=0).max()<.001
        assert m['success'] and m['held_lift_steps']>=4 and m['lift_mm']>55 and m['release'] and m['support']
        assert m['stable'] and m['center_error_mm']<=50 and not z['touch'][-10:].any()
    return dict(m,hashes={f:digest(folder/f) for f in ('episode.json','rgb.npy','signals.npz')})

def main():
    ids=[int(x) for x in sys.argv[1:]] or list(STARTS)
    rows=[audit(i) for i in ids]
    assert len(set(r['session'] for r in rows))==len(rows)
    counts=collections.Counter(r['scenario'] for r in rows)
    total=sum(r['supervised_steps'] for r in rows)
    print('AUDIT',len(rows),counts,'expert actions',total)
    if len(sys.argv)==1:
        assert counts==dict(height=20,lateral=10,early=10,delay=10)
        assert {m['source_id'] for m in rows}==set(TRAIN)
        write(EXP/'results/manifest.json',dict(rows=rows,train=ids,counts=counts,
             supervised=total,parent=CFG['selected_sha256']))
if __name__=='__main__':main()
