"""One direct, vision-guided right-arm transfer. USD is used as a static calibration source only."""
import os,json,sys,time
from functools import lru_cache
from pathlib import Path
import numpy as np
from scipy.spatial.transform import Rotation,Slerp
from pxr import Usd
from sim_ros2.pico_motion import Motion
from sim_ros2.pico_right import midpoint,metal_tips
from target_geometry import geometry
from pico_guard import Guard,PERIOD,Q_TOL,require
out=Path(os.environ['OUT'])
job=out.parent
read=lambda f:json.loads((job/f).read_text())
ref,status=read('snapshot.json')
lens=read('right_wrist_lens.json')
stage=Usd.Stage.Open('sim_ros2/flat_d455.usda')
g=Guard(stage,ref,status,grasp=True)
require(g.jaw==995 and g.held_at is None and not g.dropped and PERIOD==.05,'starting gripper')
model=g.models[0]
tips=metal_tips(stage)
q=g.origin[0,:6].copy()
park=q.copy()
opened=g.width*.001
@lru_cache(maxsize=512)
def offset(w):
    links=model.forward(model.angles(np.array([[*park,w]])))[0]
    return np.linalg.solve(links[7],np.r_[midpoint(links,tips),1.])
pivot=offset(opened)
ik=Motion(model,g.motion.limits,q,pivot)
home,down,fr=ik.tool(0,q)
cam=fr[6]@np.array(json.load(open('sim_ros2/preview/soft_side_pick/wrist-check.json'))['camera_to_link6'])
if sys.argv[1:]==['preview']:
    # Network-isolated, fixed park snapshot, no execution artifact. Only the
    # static calibration and kinematic model persist between observations.
    from visual import Planner, ANCHORS
    from g6_clearance import ClearanceError
    print('PREVIEW ready',flush=True)
    for line in sys.stdin:
        t=time.monotonic()
        try:
            frame=json.loads(line)
            d,*_=geometry(frame['site'],frame['lens'],cam,ref,park)
            d.update(online=True)
            Planner(g,stage,d,job).check_anchors()
            result=dict(anchors=len(ANCHORS),pick_mm=d['pick_mm'],drop_mm=d['drop_mm'])
        except (ValueError,ClearanceError,AssertionError) as exc:
            result=dict(error=str(exc))
        result['ik_ms']=round((time.monotonic()-t)*1000,2)
        print('PREVIEW',json.dumps(result,allow_nan=False),flush=True)
    raise SystemExit(0)

site=read('target.json')
if read('request.json').get('isaac'):
    from isaac_paths import generate
    generate(g,stage,job,site,lens,cam,ref,park,read('request.json')['sample'])
    raise SystemExit(0)
d,pick,drop,r=geometry(site,lens,cam,ref,park)
path=out/'direct.json'
if read('request.json')['online']:
    from visual import Planner, ANCHORS
    d.update(online=True, anchors=list(ANCHORS))
    planner=Planner(g,stage,d,job)
    planner.check_anchors()
    path.write_text(json.dumps(d,allow_nan=False))
    print('KEY POSES OK',len(ANCHORS),'no joint path')
    raise SystemExit(0)

pos,angle,width=home,down,opened
pts=[]
prev=g.origin.copy()
rates=np.zeros(6)
table=float('inf')
def segment(phase,n,end,rot,w):
    global pos,angle,width,q,prev,table,rates
    arc=Slerp([0.,1.],Rotation.concatenate([angle,rot]))
    for k in range(1,n+1):
        t=k/n
        u=t**3*(10+t*(-15+6*t))
        dest=pos+(end-pos)*u
        target=arc(u)
        gap=width+(w-width)*u
        tip_target=dest+target.apply((pivot-offset(gap))[:3])
        q=ik.solve(0,q,tip_target,target)
        if phase=='rest':
            require(max(abs(q-park))<=Q_TOL,'IK did not return to the start branch')
            q=park.copy()
        pt=np.array([[*q,gap]])
        g.limits(q)
        rates=np.maximum(rates,abs(q-prev[0,:6])/PERIOD)
        require(np.all(rates<=g.joint_rate),'joint rate')
        for m in g.models:m.segment(prev,pt,phase)
        links=model.forward(model.angles(pt))
        tip=midpoint(links[0],tips)
        np.testing.assert_allclose(tip,dest,atol=2e-6,rtol=0)
        table=min(table,float(model.distances(*model.boxes(links))[0].min()))
        reg=g.curve.register(gap*1000)
        if phase in ('grip','lift','carry','lower') or (phase=='close' and k==n and w==hold):
            reg=339
        pts.append(dict(phase=phase,issue_ms=50*(len(pts)+1),joints_deg=q.tolist(),reg=reg,
                        gap_mm=gap*1000,tip_world_mm=(tip*1000).tolist()))
        prev=pt
    pos,angle,width=end,rot,w
hold=g.curve.mm(345)/1000
rise=np.array([0.,0.,.085])
segment('settle',20,home,down,opened)
segment('approach',60,pick+rise,r,opened)
segment('descend',54,pick,r,.120)
segment('close',40,pick,r,.088)
segment('close',75,pick,r,hold)
segment('grip',24,pick,r,hold)
segment('lift',20,pick+[0,0,.015],r,hold)
segment('lift',20,pos,r,hold)
segment('lift',47,pick+rise,r,hold)
segment('carry',200,drop+rise,r,hold)
segment('lower',54,drop,r,hold)
segment('lower',12,drop,r,hold)
segment('open',40,drop,r,.088)
segment('open',40,drop,r,.120)
segment('retreat',54,drop+rise,r,opened)
segment('recover',160,pick+rise,r,opened)
segment('recover',60,home,down,opened)
segment('recover',16,home,down,opened)
segment('rest',32,home,down,opened)
assert len(pts)==1028
d.update(points=pts, peak_deg_s=rates.tolist(), min_table_mm=table*1000)
path.write_text(json.dumps(d,allow_nan=False))
print('KINEMATICS OK',len(pts),'peak deg/s',rates,'table mm',table*1000)
