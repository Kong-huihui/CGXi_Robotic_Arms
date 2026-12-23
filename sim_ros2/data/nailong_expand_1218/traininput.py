import numpy as np,json,sys
from pathlib import Path
from scipy.spatial.transform import Rotation
import csv
root=Path('out/simulation')
rows={int(a['id']):a for a in csv.DictReader((root/'beam_camera_200/poses.csv').open())}
def rays():
    c=json.loads((root/'beam_camera_200/camera.json').read_text())
    k1,k2,p1,p2,k3=c['coefficients']
    v,u=np.indices((240,424),dtype=float)
    x0,y0=(u-c['cx'])/c['fx'],(v-c['cy'])/c['fy']
    x,y=x0,y0
    for _ in range(10):
        r=x*x+y*y
        f=1+r*(k1+r*(k2+r*k3))
        a,b=x*f,y*f
        x=(x0-2*p1*a*b-p2*(r+2*a*a))/f
        y=(y0-2*p2*a*b-p1*(r+2*b*b))/f
    (np.stack((x,y),-1)*213/[448,264]+.5).astype('f').tofile('rays.bin')
def frames(i):
    scene=rows[i]
    model=np.load(scene['face']+'.npz')
    if i==0:raise ValueError
    if not Path('baked/%02d.npz'%i).exists():
        if len(sys.argv)<3:raise FileNotFoundError
        M=np.repeat(model['init'][None],int(sys.argv[2]),axis=0)
        x=np.zeros((len(M),5))
    else:
        f=np.load('baked/%02d.npz'%i)
        assert np.array_equal(f['links'],model['links'][:-1])
        pose=f['pose']
        assert np.linalg.norm(pose[0,:3]*1000-[float(scene['x_mm']),float(scene['y_mm']),847])<2
        data=np.concatenate((f['arm'][::3],pose[::3,None,:]),axis=1)
        M=np.tile(np.eye(4),(len(data),14,1,1))
        M[:,:13,:3,3]=data[:,:,:3]
        M[:,:13,:3,:3]=Rotation.from_quat(data[:,:,3:].reshape(-1,4)).as_matrix().reshape(-1,13,3,3)
        avail=np.clip((pose[:,2]-.847)/.021,0.,1.)
        free=0;z=[]
        for a in avail:
            free=min(a,free-np.expm1(-1/3)*(a-free))
            z.append(free)
        x=np.c_[np.maximum(f['comp'][::3],0),z[::3]]
        assert len(data)==len(json.loads((root/'pick_200'/('%02d.json'%i)).read_text())['points'])*1.0
    cam=np.stack([np.broadcast_to(model['beam'],(len(M),4,4)),M[:,6]@model['wrist']],axis=1)
    a=np.c_[M.reshape(len(M),-1),np.linalg.inv(cam).reshape(len(M),-1),x,cam[:,:,:3,3].reshape(len(M),6)].astype('f')
    assert a.shape[1]==267 and np.isfinite(a).all()
    return a
if __name__=='__main__':
    rays()
    frames(int(sys.argv[1])).tofile('input.bin')

