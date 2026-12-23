"""Freeze eight spatially separated evaluation starts before either training run."""
import numpy as np
from design import ROOT,EXP,read,write
FOLDER=EXP/'results/fresh'
IDS=list(range(200,208))

def make():
    rng=np.random.default_rng(214501)
    centre=np.array([-45.,-272.])
    prev=[]
    for i in range(0,100,5):
        e=read(ROOT/f'data/episode_{i:03}/episode.json')
        prev.append(np.array([e['x'],e['y']])*1000)
    task=read(ROOT/'run/CGXi_right_plush_100/prompts.json')
    def freeze(f,d):
        if f.exists():assert read(f)==d
        else:
            f.parent.mkdir(exist_ok=True,parents=True)
            write(f,d)
    freeze(FOLDER/'run/CGXi_right_plush_100/prompts.json',task)
    for j,i in enumerate(IDS):
        for _ in range(2000):
            r=98*np.sqrt(rng.uniform(.04,1.))
            theta=(j+rng.uniform(.08,.92))*np.pi/4
            a=centre+r*np.array([np.cos(theta),np.sin(theta)])
            separation=float(np.linalg.norm(prev-a,axis=1).min())
            if separation>=17.:break
        else:raise ValueError('Failed to separate test starts')
        prev.append(a)
        c=dict(id=i,kind='standing',split='fresh',x=a[0]*.001,y=a[1]*.001,
            pose=[*a.tolist(),0.,0,0,90],min_separation_mm=separation,**task['standing'])
        freeze(FOLDER/f'data/episode_{i:03}/episode.json',c)
        print(i,np.round(a,1),round(separation,1))
if __name__=='__main__':make()
