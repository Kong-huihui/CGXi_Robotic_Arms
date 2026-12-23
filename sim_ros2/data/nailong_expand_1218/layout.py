import re,json,csv,random
from pathlib import Path
import numpy as np
from collections import Counter
rng=np.random.default_rng(12182026)
base=Path('../c6_nailong_20261217')
folder=Path('out/simulation/beam_camera_200')
meta=json.loads((base/'simulation/beam_camera_100/poses.json').read_text())
orig=meta['poses']
train=json.loads((base/'gr00t/data/train/meta/source_ids.json').read_text())
val=json.loads((base/'gr00t/data/validation/meta/source_ids.json').read_text())
evalset=json.loads(Path('../nailong_rank_1218/layout.json').read_text())['cases']
def pos(p):return [p['dx_mm'],p['inward_mm']]
candidates=np.mgrid[-40:41,0:161].reshape(2,-1).T
def nearest(xy):
 return np.sqrt(((candidates[:,None,:]-np.array(xy))**2).sum(2).min(1))
good=(nearest(list(map(pos,evalset)))>7)&(nearest([pos(orig[i-1]) for i in val])>7)
candidates=candidates[good]
dist=nearest(list(map(pos,orig)))
# Source scenarios set only the pose, never replay a command stream.
# Use unmodified local orientations and independently solve at each new XY.
groups=[
[96,96,81,23,96,81,23,96,23,96,37,57,51,1,37,51,1,57,37,51,15,38,13,69,43,17,73,82,98,79,36,65,25,52,81,79],
[87,16,30,48,99,87,16,48,99,30,48,99,87,16,8,60,4,66,78,28,72,34,88,31],
[10,12,33 if 33 in train else 10,84,40,61,12,10,84,40,61,100,47,39,18,56,54,68,20,50],
[35,27,32,77,5,53,35,27,77,5,32,53,86,19,42,11,62,94,9,95]]
assert all(i in train for group in groups for i in group)
chosen=[]; jobs=[]; bands=[]
for g,group in enumerate(groups):
 for k,src in enumerate(group):
    p=orig[src-1]
    if g==0 and k<10: lo,hi=(-40,12,135,160)[2:]; xl,xh=(-40,12)
    elif g==0 and 10<=k<15:lo,hi=0,70;xl,xh=14,40
    elif g==0 and 15<=k<20:lo,hi=88,160;xl,xh=8,40
    elif g==1 and k<9:lo,hi=92,160;xl,xh=-40,3
    elif g==2 and k<7:lo,hi=40,105;xl,xh=-40,20
    elif g==3 and k<6:lo,hi=116,160;xl,xh=-40,40
    else:lo,hi=0,160;xl,xh=-40,40
    ok=(candidates[:,0]>=xl)&(candidates[:,0]<=xh)&(candidates[:,1]>=lo)&(candidates[:,1]<=hi)
    score=dist+rng.uniform(0,.9,len(dist))
    ix=np.argmax(np.where(ok,score,-1))
    if dist[ix]<4.5:ix=np.argmax(score)
    x,y=map(int,candidates[ix]);assert dist[ix]>=4.5
    dist=np.minimum(dist,nearest([[x,y]]))
    i=101+len(chosen)
    q=dict(p,id=i,dx_mm=x,inward_mm=y,x_mm=x-17,y_mm=y-335,usd=f'{i}.usda',preview=False)
    def move(m):
        a,b,z=map(float,m[1].split(','))
        return f"double3 xformOp:translate = ({a+(x-p['dx_mm'])/1000}, {b+(y-p['inward_mm'])/1000}, {z})"
    txt,n=re.subn(r'double3 xformOp:translate = \(([^)]+)\)',move,(folder/p['usd']).read_text())
    assert n==5
    (folder/q['usd']).write_text(txt)
    chosen.append(q)
    jobs.append(dict(id=i,source=src))
assert len(chosen)==100
meta['poses']=orig+chosen
(folder/'poses.json').write_text(json.dumps(meta,indent=2))
with (folder/'poses.csv').open('w') as f:
 w=csv.DictWriter(f,fieldnames=list(orig[0]));w.writeheader();w.writerows(meta['poses'])
Path('jobs.json').write_text(json.dumps(jobs,indent=2))
print('poses',len(chosen),Counter((p['face'],p['head']) for p in chosen),'far',sum(p['inward_mm']>=120 for p in chosen),'tilted',sum(abs(p['edge_deg'])>=12 for p in chosen))

