"""Offline, single-right-arm Lula experiment. stdout contains metrics only."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

import numpy as np
from pxr import Usd
from scipy.optimize import nnls
from scipy.spatial.transform import Rotation as R
import yaml

from clearance import SCENE
from g6_clearance import ClearanceError
from pico_guard import Guard
from sim_ros2.pico_right import RECORD
from sim_ros2.official import rmp_worker
from sim_ros2.official.adapter import model_data, pose
from sim_ros2.official.replay.conditioning import adjust

# Position gain, damping, orientation metric, fraction of buffered joint advance.
PROFILES = dict(base=(80,120,10,0), position=(120,110,10,0), wrist=(80,120,5,0),
                predict=(80,120,10,.5), mix=(120,110,8,.5), strong=(150,110,10,.65))

PROFILES.update(mild=(95,120,10,0), lead=(80,120,10,.2), soft=(95,120,8,.15),
                balance=(105,120,7,.25), gain=(110,120,10,0), axis=(80,120,3,.25),
                mid=(100,120,10,.35), gentle=(90,120,8,.08))

PROFILES.update(aim=(110,120,5,0), fast=(130,120,5,0), progress=(100,120,5,.10),
                zboost=(140,145,6,0), lessbase=(110,120,8,0), loose=(100,120,10,0),
                free=(80,120,10,0), damp=(145,160,10,0))

PROFILES.update(rise=(100,120,10,0), lift=(110,120,10,0), vertical=(80,120,10,0))
LIFT_BIAS = dict(rise=.35, lift=.55, vertical=.65)

# Scale buffered advance down near the work surface. Negative values here
# denote this experimental schedule, not negative time prediction.
PROFILES.update(taper=(80,120,10,-.5), track=(100,120,10,-.45), light=(90,120,10,-.30),
                taper2=(110,120,10,-.50), high=(100,120,10,-.60))

def solver(g, profile):
    p,d,w,_ = PROFILES[profile] if isinstance(profile,str) else profile
    model = model_data(g.motion,g.low,g.high,g.joint_rate)
    model.update(spheres=[],velocity=float(np.deg2rad(min(g.joint_rate))),joint_tuning='pico')
    load = yaml.safe_load
    def config(text):
        cfg = load(text)
        cfg['rmp_params']['target_rmp'].update(accel_p_gain=float(p),accel_d_gain=float(d))
        cfg['rmp_params']['axis_target_rmp']['metric_scalar'] = float(w)
        return cfg
    with patch.object(yaml,'safe_load',config):
        return rmp_worker.create(model)

def fit(rows):
    x,y = [],[]
    for i in range(10,len(rows)):
        history = rows[i-10:i][::-1]
        if all(t['arm_sent'] for t in history):
            x.extend(np.array([t['intent']['joints'] for t in history]).T)
            y.extend(rows[i]['q_deg'])
    return np.array(x),np.array(y)

def grips(rows):
    clip=[]
    for r in rows:
        if r['kind']=='start':
            clip=[r]
        elif clip and r['kind']=='wait_input':
            clip.append(dict(r,tracking=clip[-1]['tracking']))
        elif clip and r['mode']=='FOLLOW' and r['tracking'] and r['kind']!='stop':
            clip.append(r)
        elif clip:
            yield clip
            clip=[]
    if clip:
        yield clip

def run(g,worker,clip,weights,predict,anchor_weight,lift,adaptive=None, audit=False):
    robot,kin,world,policy=worker
    wc = g.motion.guard
    base=np.linalg.inv(wc.pre[0,0])
    q=np.array(clip[0]['q_deg'])
    p0,r0,_=g.motion.tool(0,q)
    anchor=q[0]
    prev=q.copy()
    history=np.tile(q,(len(weights),1))
    point=np.array([[*q,clip[0]['actual_mm']/1000]])
    cmd=point.copy()
    rows=[]
    if adaptive: adaptive.reset(p0)
    for row in clip[1:]:
        tr=row['tracking']
        q=weights@history
        actual=np.array([[*q,row['actual_mm']/1000]])
        wc.segment(point,actual,'feedback')
        if audit:
            # In the final audit sample the delayed joint/gap interpolation
            # at 240 Hz as well as checking the continuous swept segment.
            for step in range(1,13):
                observed = point+(actual-point)*(step/12)
                frames=wc.forward(wc.angles(observed))
                centre, half=wc.boxes(frames)
                wc._require(*wc.distances(centre,half),'substep')
                wc.check_self(frames,centre,half,None,'substep')
        point=actual
        p,r,_=g.motion.tool(0,q)
        goal=p0+np.array(tr['target_mm'])/1000
        rot=R.from_rotvec(tr['target_deg'],degrees=True)*r0
        # Only anticipate upward error, smoothly saturating at 50 mm.
        aim=goal.copy()
        aim[2]+=lift*.05*np.tanh(max(0.,goal[2]-p[2])/.05)
        target=base@pose(aim,rot)
        table=wc.distances(*wc.boxes(wc.forward(wc.angles(actual))))[0].min()*1000
        fraction=predict if predict>=0 else -predict*np.clip((table-50)/60,0.,1.)
        if adaptive:
            fraction=adaptive.update(kin,q,goal,p)
        x=np.radians(q+fraction*(history[0]-q))
        v=np.radians((q-prev)/.05)
        initial=x.copy()
        ref=x.copy()
        ref[0]+=anchor_weight*(np.radians(anchor)-ref[0])
        policy.set_cspace_attractor(ref)
        policy.set_end_effector_position_attractor(target[:3,3].copy())
        policy.set_end_effector_orientation_attractor(rmp_worker.lula.Rotation3(target[:3,:3].copy()))
        if adaptive:
            adaptive.set_targets(ref,target)
        a=np.zeros(6)
        for _ in range(12):
            policy.eval_accel(x,v,a)
            if adaptive: adaptive.blend(x,v,a)
            x+=v/240
            v+=a/240
        out=np.degrees(adjust(kin,'cgxi_fingertip',initial,x)) if row['arm_sent'] else history[0]
        if adaptive and row['arm_sent']:
            out=adaptive.condition(q,out)
        g.limits(out)
        if np.any(np.maximum(abs(out-q),abs(out-history[0]))>g.joint_rate*.05+1e-5):
            raise ClearanceError('joint step')
        new=np.array([[*out,point[0,6]]])
        wc.segment(cmd,new,'command')
        rows.append([row['index'],np.linalg.norm(p-goal)*1000,np.degrees((r*rot.inv()).magnitude()),
                     np.linalg.norm(q-row['q_deg']),np.sum(abs(q-prev)),table,(p[2]-p0[2])*1000,
                     tr['target_mm'][2],tr['distance_mm'],np.linalg.norm(out-history[0]),
                     np.linalg.norm((q-prev)-(prev-last)) if len(rows) else 0, row["kind"]!="wait_input"])
        if adaptive:
            rows[-1].extend([adaptive.alpha, adaptive.sigma, fraction])
        if audit:
            rows[-1].append(q.tolist())
        cmd=new
        last,prev=prev,q
        history=np.vstack([out,history[:-1]])
    return rows

def main(profile,folder):
    record=json.loads(RECORD.read_text())
    g=Guard(Usd.Stage.Open(str(SCENE)),record,record['status'])
    worker=solver(g,profile)
    data=[]
    for i in range(1,5):
        d=Path(folder)/f'reset-{i:03}'
        info=json.loads((d/'session.json').read_text())
        assert info['planner']=='rmpflow' and info['hand_gain']==info['rotation_gain']==1 and info['planning_hz']==20
        data.append([json.loads(l) for l in (d/'trace.jsonl').open()])
    x,y=[np.concatenate(z) for z in zip(*(fit(rows) for rows in data[:3]))]
    w=nnls(x,y)[0]
    w/=w.sum()
    x,y=fit(data[3])
    print(json.dumps(dict(profile=profile,kernel=w.tolist(),validation_deg=float(np.mean((x@w-y)**2)**.5))))
    for i,rows in enumerate(data,1):
        for clip in grips(rows):
            if len(clip)<2: continue
            result=dict(session=i,start=clip[0]['index'],frames=len(clip)-1)
            try:
                result['rows']=run(g,worker,clip,w,PROFILES[profile][3],dict(lessbase=.5,loose=.25,free=0).get(profile,1),LIFT_BIAS.get(profile,0))
            except ClearanceError as exc:
                result['excluded']=str(exc)
            print(json.dumps(result,allow_nan=False))

if __name__=='__main__':
    main(*sys.argv[1:])
