"""Generate matched USD scenes and nominal paths, then select after PhysX."""
import hashlib
import json
import math
from pathlib import Path
import re


def variants(sample):
    # One set of coefficients per movement. Independent of the 20 Hz clock.
    a=math.radians(137.508*sample)
    lift=round(3+2*math.sin(a),1)
    bow=round((1 if sample%2 else -1)*(15+6*math.cos(a)),1)
    pitch=round(math.cos(a),1)
    offset=round(1.5*math.sin(a),1)
    yield dict(lift_mm=lift,bow_mm=bow,pitch_deg=pitch,offset_mm=offset)
    yield dict(lift_mm=round(1-lift,1),bow_mm=-bow,pitch_deg=-pitch,offset_mm=-offset)
    # Keep the measured grasp if the small changes in contact geometry fail.
    yield dict(lift_mm=-2,bow_mm=round(23+10*math.cos(a),1),
               pitch_deg=0,offset_mm=0)
    yield dict(lift_mm=0,bow_mm=0,pitch_deg=0,offset_mm=0)


def adjusted(site, variation):
    return dict(site,pitch=site['pitch']+variation['pitch_deg'],
                offset_mm=site['offset_mm']+variation['offset_mm'])


def scene_text(site,body):
    import numpy as np
    from scipy.spatial.transform import Rotation
    from sim_ros2.plan_table_batch import SCENES
    # Same four elastic contact patches and camera rig as the calibrated 100 scenes.
    if site['face']!='up':
        raise ValueError('expected supine calibration')
    rot=Rotation.from_euler('z',site['edge_deg']+(180 if site['head']=='right' else 0),degrees=True)
    parts=iter([(0,0,0),(-37,-41,0),(-37,41,0),(43,-39.5,0),(43,39.5,0)])
    text=(SCENES/'03.usda').read_text().replace('./layers/up.usdc',str((SCENES/'layers/up.usdc').resolve()))
    def position(_):
        return 'double3 xformOp:translate = '+str(tuple(map(float,(body+rot.apply(next(parts)))*.001)))
    text,n=re.subn(r'double3 xformOp:translate = \([^)]+\)',position,text)
    quat=str(tuple(map(float,np.roll(rot.as_quat(),1))))
    text,m=re.subn(r'quatd xformOp:orient:layout = \([^)]+\)','quatd xformOp:orient:layout = '+quat,text)
    if n!=5 or m!=5:
        raise ValueError('unexpected calibrated USD layout')
    return text


def generate(g,stage,job,site,lens,cam,ref,park,sample):
    import numpy as np
    from g6_clearance import ClearanceError
    from pico_guard import require,PERIOD
    from target_geometry import geometry
    from visual import Planner, ANCHORS
    out=job/'plan'
    results=[]
    feasible=0
    for idx,v in enumerate(variants(sample),1):
        # Evaluate one subtle grasp change and one familiar grasp together.
        # Try the other direction or straight fallback on a geometry rejection.
        if idx==2 and feasible:continue
        if feasible==2:break
        entry=dict(id=idx,variation=v)
        results.append(entry)
        s=adjusted(site,v)
        d,pick,drop,_=geometry(s,lens,cam,ref,park)
        d.update(online=True,anchors=list(ANCHORS),variation=v)
        body=pick*1000
        body[:2]+=np.subtract(d['goal_mm'],drop[:2]*1000)
        body[2]=847
        planner=Planner(g,stage,d,job)
        prev=g.origin
        q=park
        points=[]
        try:
            for i in range(len(planner.points)):
                q,pt=planner.target(i,q)
                require(np.all(abs(q-prev[0,:6])<=g.joint_rate*PERIOD),'nominal joint rate')
                for model in g.models:model.segment(prev,pt,'candidate '+planner.points[i]['phase'])
                points.append(dict(planner.points[i],joints_deg=q.tolist(),
                                   tip_world_mm=(planner.pose(i)[0]*1000).tolist()))
                prev=pt
            # Exercise the same shifted observations as the offline controller
            # test while there are still alternatives to choose from.
            prev=g.origin
            q=park
            for i in range(len(planner.points)):
                planner.sense(i,'test','shift')
                q,pt=planner.target(i,q)
                require(np.all(abs(q-prev[0,:6])<=g.joint_rate*PERIOD),'shifted joint rate')
                for model in g.models:model.segment(prev,pt,'shifted '+planner.points[i]['phase'])
                prev=pt
        except ClearanceError as exc:
            entry['excluded']=str(exc)
            continue
        usd=f'{idx:02}.usda'
        (out/usd).write_text(scene_text(s,body))
        sim=dict(simulation_only=True,scene=usd,physics_hz=240,render_hz=60,
                 speed_factor=2,control_hz=20,initial_gap_mm=g.width,initial_q_deg=park.tolist(),
                 start_mm=body.tolist(),goal_mm=d['goal_mm'],points=points,reference=d)
        (out/f'{idx:02}.json').write_text(json.dumps(sim,allow_nan=False,separators=(',',':')))
        entry.update(pick_mm=d['pick_mm'],drop_mm=d['drop_mm'])
        feasible+=1
        print('CANDIDATE',entry,flush=True)
    (out/'candidates.json').write_text(json.dumps(results,allow_nan=False,indent=2))


def evaluate(job,physics):
    """Run the existing isolated batch on all feasible alternatives together."""
    plan=job/'plan'
    rows=json.loads((plan/'candidates.json').read_text())
    ids=[r['id'] for r in rows if 'excluded' not in r]
    if ids:physics(' '.join(map(str,ids)))
    chosen=None
    for row in rows:
        if 'excluded' in row:continue
        idx=row['id']
        raw=(plan/f'{idx:02}.json').read_bytes()
        result=json.loads((job/f'sim/{idx:02}.json').read_text())
        if (result['plan_sha256']!=hashlib.sha256(raw).hexdigest() or result['id']!=idx
                or result['batch']!=ids or result['steps']!=1028*12 or result['physics_hz']!=240
                or result['control_hz']!=20):
            raise ValueError('PhysX result does not match nominal path')
        row['physics']=result
        if chosen is None and result['passed'] and all(result['checks'].values()):
            chosen=idx
            ref=json.loads(raw)['reference']
            ref.update(source='isaac_physx',isaac_id=idx,plan_sha256=result['plan_sha256'])
    (plan/'selection.json').write_text(json.dumps(dict(chosen=chosen,candidates=rows),allow_nan=False,indent=2))
    if chosen is None:
        raise NoCandidate('no validated candidate for this placement')
    (plan/'direct.json').write_text(json.dumps(ref,allow_nan=False))
    print('ISAAC SELECTED',chosen,ref['variation'],flush=True)
    return chosen


class NoCandidate(ValueError):
    pass
