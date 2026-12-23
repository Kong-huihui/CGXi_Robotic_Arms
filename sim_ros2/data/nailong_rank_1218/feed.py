import os, time, sys, zlib, base64,json, subprocess
from pathlib import Path
import numpy as np
from scipy.spatial.transform import Rotation
from PIL import Image
D=Path('/home/kong/Desktop/CGxi/.isaacsim-local/check/duo.fDMXwInr')
cases=json.loads(Path('layout.json').read_text())['cases']
cache={face:dict(np.load(D/(face+'.npz'))) for face in ('up','down')}
def draw(face):
    return subprocess.Popen(['stdbuf','-o0','./draw',face+'.bin'],cwd=D,stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=dict(os.environ,__GL_SHADER_DISK_CACHE='0',__EGL_VENDOR_LIBRARY_FILENAMES='/usr/share/glvnd/egl_vendor.d/10_nvidia.json'))
def matrices(face,arms,toy,comp,free):
    model=cache[face]
    data=np.concatenate([arms,toy[:,None]],axis=1)
    M=np.tile(np.eye(4),(len(data),14,1,1))
    M[:,:13,:3,3]=data[:,:,:3]
    M[:,:13,:3,:3]=Rotation.from_quat(data[:,:,3:].reshape(-1,4)).as_matrix().reshape(-1,13,3,3)
    cam=np.stack([np.broadcast_to(model['beam'],(len(M),4,4)),M[:,6]@model['wrist']],axis=1)
    a=np.c_[M.reshape(len(M),-1),np.linalg.inv(cam).reshape(len(M),-1),np.maximum(comp,0),free,cam[:,:,:3,3].reshape(len(M),6)].astype('f')
    assert a.shape==(len(data),267) and np.isfinite(a).all()
    return a
def main():
    trial=sys.argv[1]
    out=Path(Path(trial+'.log').read_text().splitlines()[0].split()[1])
    bridge=Path('bridge')
    assert (bridge/'ready').exists()
    render={k:draw(k) for k in cache}
    inputs=[]
    free=np.zeros(len(cases))
    before=-1
    while not (out/'results.npz').exists():
        if not (out/'obs.npz').exists():
            if 'Traceback' in Path(trial+'.log').read_text()[-1400:]:raise RuntimeError('sim failure')
            time.sleep(.01);continue
        z=dict(np.load(out/'obs.npz'))
        i=int(z['step'])
        raw=np.zeros((len(cases),2,256,256,3),dtype=np.uint8)
        for j,c in enumerate(cases):
            face=c['face']
            assert np.array_equal(z['links'],cache[face]['links'][:-1])
            a=np.clip((z['plush'][j,2]-.847)/.021,0,1)
            free[j]=min(a,free[j]-np.expm1(-(i-before))*(a-free[j]))
            mats=matrices(face,z['arms'][j:j+1],z['plush'][j:j+1],z['comp'][j:j+1],free[j:j+1])
            p=render[face]
            p.stdin.write(mats.tobytes());p.stdin.flush()
            im=Image.frombytes('RGBA',(424,480),p.stdout.read(424*480*4)).convert('RGB')
            for k in range(2):
                thumb=im.crop((0,k*240,424,(k+1)*240)).resize((256,144),Image.Resampling.LANCZOS)
                raw[j,k,56:200]=np.asarray(thumb)
        inputs.append(raw)
        before=i
        msg=dict(state=z['state'].tolist(),rgb=base64.b64encode(zlib.compress(raw.tobytes(),1)).decode())
        if i==0:msg['seed']=int(os.environ.get('SEED','42'))
        (bridge/'msg').write_text(json.dumps(msg))
        (bridge/'msg').replace(bridge/'ask')
        while not (bridge/'result').exists():
            if not (bridge/'ready').exists():raise RuntimeError('relay ended')
            time.sleep(.005)
        pred=np.array(json.loads((bridge/'result').read_text()))
        (bridge/'result').unlink()
        (out/'obs.npz').unlink()
        np.save(out/'tmp.npy',pred)
        (out/'tmp.npy').replace(out/'act.npy')
        if i%80==0:print(i,'q0',z['state'][0].round(2),'target',pred[0,-1].round(2),flush=True)
    for p in render.values():p.stdin.close();p.wait()
    np.save(out/'inputs.npy',np.stack(inputs))
    print('SAVED',out,len(inputs))
if __name__=='__main__':main()

