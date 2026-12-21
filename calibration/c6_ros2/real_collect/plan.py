"""Plan at the measured pose and append an empty-hand return outside the demonstration."""
from pathlib import Path
import os,json,re
import numpy as np
from scipy.spatial.transform import Rotation,Slerp
from sim_ros2 import plan_table_batch as mod
from sim_ros2.pico_right import midpoint
from pico_guard import Q_TOL, Gap
from pxr import Usd

out=Path(os.environ['OUT'])
job=out.parent
ref,status=json.loads((job/'snapshot.json').read_text())
site=json.loads((job/'site.json').read_text())
p=mod.Planner()
assert np.max(np.abs(np.subtract(p.park,ref['q_deg'])))<=Q_TOL
assert status['mode']==103 and status['moving']==status['queue']==0
assert ref['gripper'][-1]['0x0202']==995 and ref['gripper'][-1]['0x0201']==1
x,y,angle=map(float,(site['x_mm'],site['y_mm'],site['edge_deg']))
face,head=site['face'],site['head']
assert face in ('up','down') and head in ('left','right')
rot=Rotation.from_euler('z',angle+(180 if head=='right' else 0),degrees=True)*Rotation.from_euler('x',180 if face=='down' else 0,degrees=True)
base=np.array([x,y,847.])/1000.
parts=iter([(0,0,0),(-37,-41,0),(-37,41,0),(43,-39.5,0),(43,39.5,0)])
src=mod.SCENES
text=(src/'03.usda').read_text().replace('./layers/up.usdc',str((src/'layers'/f'{face}.usdc').resolve()))
text,n=re.subn(r'double3 xformOp:translate = \([^)]+\)',lambda m:'double3 xformOp:translate = '+str(tuple(map(float,base+rot.apply(next(parts))*.001))),text)
assert n==5
text,n=re.subn(r'quatd xformOp:orient:layout = \([^)]+\)','quatd xformOp:orient:layout = '+str(tuple(map(float,np.roll(rot.as_quat(),1)))),text)
assert n==5
(out/'01.usda').write_text(text)
mod.SCENES=out
row=dict(site,id=1,usd='01.usda')
params={'up':{'left':(24,14,11),'right':(30,30,11)},'down':{'left':(24,45,-1.5),'right':(30,28,9.5)}}
pitch,offset,height=site.get('profile',params[face][head])
curve=Gap(Usd.Stage.Open('sim_ros2/flat_d455.usda'))
d=p.solve(row,pitch,offset,height,curve.mm(345))
pts=d['points']
record=[a for a in pts if a['phase'] not in ('rest','recover')]
assert len(record)==1444
for a in pts:
    a['record']=a['phase'] not in ('rest','recover')
    # The measured contact register 345 corresponds to a commanded 58 mm (339).
    a['reg']=curve.register(a['gap_mm'])
    if a['phase'] in ('grip','lift','carry','lower') or a['issue_ms']==478*50:
        a['reg']=339
q=np.array(pts[-1]['joints_deg'])
prev=np.array([[*q,p.opened]])
pos,r,_=p.ik.tool(0,q)
for num,end,r1 in [(320,np.r_[np.array(d["pick_mm"][:2])*.001,pos[2]],r),(120,p.home,p.down),(16,p.home,p.down)]:
    arc=Slerp([0,1],Rotation.concatenate([r,r1]))
    for k in range(1,num+1):
        u=k/num
        a=u**3*(10+u*(-15+6*u))
        point=pos+a*(end-pos)
        q=p.ik.solve(0,q,point,arc(a))
        if num==16:
            np.testing.assert_allclose(q,p.park,atol=.002,rtol=0)
            q=p.park.copy()
        pt=np.array([[*q,p.opened]])
        assert np.all(abs(q-prev[0,:6])*20<=p.rates)
        p.guard.segment(prev,pt,'return')
        tip=midpoint(p.guard.forward(p.guard.angles(pt))[0],p.tips)
        np.testing.assert_allclose(point,tip,atol=2.e-6,rtol=0)
        pts.append(dict(phase='recover',issue_ms=50*(len(pts)+1),record=False,reg=995,
                        gap_mm=p.opened*1000,joints_deg=q.tolist(),tip_world_mm=(tip*1000).tolist()))
        prev=pt
    pos,r=end,r1
# Keep the original end points and 20 Hz control period. Draw every other
# sample of each moving segment, retaining the grip and lift dwell times.
# Recheck the faster trajectory at its actual command intervals.
demo=pts[:1444]
back=pts[-456:]
fast=[]
for start,stop,step in [(0,20,1),(20,478,2),(478,502,1),(502,542,2),
                        (542,562,1),(562,1164,2),(1164,1176,1),(1176,1444,2)]:
    fast.extend(demo[start+step-1:stop:step])
d['demo_points']=len(fast)
d['speed_factor']=2
# Keep the stage recovery time for face-down poses. The arm can travel
# back while released stuffing relaxes.
ret=back[1:440:2]+back[440:]
rest=pts[1444:1444+32] if face=='up' else pts[-488:-456]
assert all(a['phase']=='rest' for a in rest)
fast+=ret
if face=='down':
    fast+=[dict(ret[-1]) for _ in range(400-len(ret))]
fast+=[dict(ret[-1],phase='rest') for _ in range(32)]
prev=np.array([[*p.park,p.opened]])
rates=np.zeros(6)
for i,a in enumerate(fast):
    a['issue_ms']=(i+1)*50
    pt=np.array([[*a['joints_deg'],a['gap_mm']/1000]])
    rates=np.maximum(rates,abs(pt[0,:6]-prev[0,:6])*20)
    assert np.all(rates<=p.rates)
    p.guard.segment(prev,pt,'2x '+a['phase'])
    prev=pt
d['peak_deg_s']=rates.tolist()
pts=d['points']=fast
d['snapshot']=ref['time']
d['site']=site
(out/'01.json').write_text(json.dumps(d,allow_nan=False,separators=(',',':')))
print('IK OK',d['pick_mm'],d['release_mm'],d['min_table_mm'],len(pts),d['peak_deg_s'])
