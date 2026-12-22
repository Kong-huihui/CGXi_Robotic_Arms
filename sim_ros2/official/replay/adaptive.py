"""Lula offline gain scheduling. No cabinet, no device writes or deployment."""
from pathlib import Path
import sys
import json

import numpy as np
from scipy.optimize import nnls
from pxr import Usd
from clearance import SCENE
from pico_guard import Guard
from g6_clearance import ClearanceError
from sim_ros2.pico_right import RECORD
from sim_ros2.official.replay.conditioning import scaled
from sim_ros2.official import rmp_worker
from delay import solver, run, fit, grips


class Schedule:
    def __init__(self, guard, peak, metric, lead, damp, floor):
        self.worker = solver(guard, (peak,120,metric,0))
        self.policy = self.worker[3]
        self.lead, self.damp, self.floor = lead, damp, floor
        self.acc = np.zeros(6)

    def reset(self, position):
        self.alpha = self.speed = 0.
        self.previous = position

    def update(self, kin, q, goal, position):
        jac = scaled(kin.jacobian(np.radians(q), 'cgxi_fingertip'))
        _, sv, vt = np.linalg.svd(jac)
        self.sigma, self.weak = sv[-1], vt[-1]
        self.speed += .35*(np.linalg.norm(goal-self.previous)/.05-self.speed)
        self.previous = goal
        error = np.linalg.norm(goal-position)
        # Smooth scheduling. Position in m, speed in m/s. Fade the extra
        # authority near singularities and near a settled target.
        mobility = self.sigma**2/(self.sigma**2+.025**2)
        self.penalty = self.damp*(1-mobility)*min(1.,(sv[-2]-sv[-1])/.008)
        demand = 1-np.exp(-((error/.055)**2+(self.speed/.14)**2))
        desired = demand*(self.floor+(1-self.floor)*mobility)
        self.alpha += .32*(desired-self.alpha)
        return self.lead*self.alpha*mobility

    def set_targets(self, ref, target):
        self.policy.set_cspace_attractor(ref)
        self.policy.set_end_effector_position_attractor(target[:3,3].copy())
        self.policy.set_end_effector_orientation_attractor(rmp_worker.lula.Rotation3(target[:3,:3].copy()))

    def blend(self,x,v,a):
        self.policy.eval_accel(x,v,self.acc)
        a += self.alpha*(self.acc-a)

    def condition(self,q,out):
        # Attenuate only the poorly conditioned joint combination.
        return out-self.penalty*((out-q)@self.weak)*self.weak


def synthetic(q):
    # Pose commands at the input of the planner, with two seconds at rest.
    for key in ['reverse','lift','wrist','near','noise','combined','turnback']:
        start=q.copy()
        if key=='near':
            start[4]=1.
        clip=[dict(q_deg=start,actual_mm=100.,index=0)]
        for i in range(1,161):
            t=min(i*.05,6.)
            sine=np.sin(np.pi*t)
            xyz=np.zeros(3)
            rot=np.zeros(3)
            if key=='reverse': xyz[0]=120*sine
            if key=='lift': xyz[2]=180*np.clip(min((t-1)/.4,(5-t)/.4),0,1)
            if key=='wrist': rot[2]=65*sine
            if key=='near': xyz[1]=65*sine
            if key=='noise': xyz[0]=1.5*np.sin(12*np.pi*t)
            if key=='combined':
                xyz[:]=[65*sine,45*np.sin(2*np.pi*t),45*(1-np.cos(np.pi*t))]
                rot[:]=[20*sine,15*np.sin(2*np.pi*t),35*sine]
            if key=='turnback': rot[0]=40*sine
            clip.append(dict(q_deg=start,actual_mm=100.,index=i,arm_sent=True,kind='arm',
                             tracking=dict(target_mm=xyz,target_deg=rot,distance_mm=None)))
        yield key,clip


def endurance(q):
    clip=[dict(q_deg=q,actual_mm=100.,index=0)]
    for i in range(1,2401):
        phi=2*np.pi*(i%120)/120
        clip.append(dict(q_deg=q,actual_mm=100.,index=i,arm_sent=True,kind='arm',
                         tracking=dict(target_mm=[55*np.sin(phi),30*np.sin(2*phi),40*(1-np.cos(phi))],
                                       target_deg=[0,12*np.sin(phi),20*np.sin(2*phi)],distance_mm=None)))
    return [('repeat',clip)]


def main(folder, split, name, *params):
    audit=split.startswith('audit-')
    split=split.removeprefix('audit-')
    record=json.loads(RECORD.read_text())
    g=Guard(Usd.Stage.Open(str(SCENE)),record,record['status'])
    worker=solver(g,name if not params else 'base')
    schedule=Schedule(g,*map(float,params)) if params else None
    data=[]
    for i in range(1,5 if split=='test' else 4):
        path=Path(folder)/f'reset-{i:03}'
        info=json.loads((path/'session.json').read_text())
        assert info['planner']=='rmpflow' and info['hand_gain']==info['rotation_gain']==1 and info['planning_hz']==20
        data.append([json.loads(l) for l in (path/'trace.jsonl').open()])
    x,y=[np.concatenate(z) for z in zip(*(fit(rows) for rows in data[:3]))]
    w=nnls(x,y)[0]
    w/=w.sum()
    print(json.dumps(dict(profile=name,params=params,kernel=w.tolist(),split=split)))
    cases=[]
    if split=='train':
        cases=[(f'{i}-{c[0]["index"]}',c) for i,a in enumerate(data,1) for c in grips(a) if len(c)>1]
    elif split=='test':
        cases=[('4-'+str(c[0]['index']),c) for c in grips(data[3]) if len(c)>1]
    elif split=='long':
        cases=endurance(data[0][0]['q_deg'])
    elif split=='stress':
        cases=list(synthetic(data[0][0]['q_deg']))
    else:
        raise ValueError(split)
    for key,clip in cases:
        result=dict(key=key,frames=len(clip)-1)
        try:
            result['rows']=run(g,worker,clip,w,0,1,0,adaptive=schedule,audit=audit)
        except ClearanceError as exc:
            result['excluded']=str(exc)
        print(json.dumps(result,allow_nan=False))


if __name__=='__main__':
    main(*sys.argv[1:])
