"""Offline PhysX comparison at fixed open metal fingertip height. No cabinet connection."""
import json
import os
import numpy as np
from scipy.spatial.transform import Rotation, Slerp

import g6_live as sim
from pico_guard import Guard
from pico_settings import Settings
from sim_ros2.pico_motion import Motion
from sim_ros2.pico_right import ToyFeedback, check_start, metal_tips, verify_links

# Stationary readback on 2026-12-16 12:55:44, register 995.
ORIGIN = np.array([72.76274228, -8.94160039, 101.22395234, 273.64477662, 17.84886041, -95.26190754])
GAP = .14499883449693463
CENTER = np.array([.040, -.400, .900])
DOWN = Rotation.from_matrix(np.diag([1., -1., -1.]))
ANGLES = (0, 10, 15)


def ease(count):
    t = np.arange(1, count+1)/count
    return t*t*(3-2*t)


def tests(pos, rot):
    for angle in ANGLES:
        tilt = Rotation.from_euler('y', -angle, degrees=True)*DOWN
        path = Slerp([0., 1.], Rotation.concatenate([rot, tilt]))
        for u in ease(60):
            yield angle, 'setup', pos + (CENTER-pos)*u, path(u)
        pos, rot = CENTER, tilt
        for _ in range(16):
            yield angle, 'center', pos, rot
        for axis, travel in enumerate((.100, .100, .040)):
            # 75 mm/s peak on each leg. Dwell at each endpoint.
            count = round(travel*20*1.5/.075)
            for sign in (1,-1):
                dest = CENTER + sign*travel*np.eye(3)[axis]
                for a,b in ((CENTER,dest),(dest,CENTER)):
                    for u in ease(count):
                        yield angle, 'XYZ'[axis], a+(b-a)*u, rot
                    for _ in range(14):
                        yield angle, 'XYZ'[axis], b, rot


class Test:
    trajectory = staticmethod(tests)
    arm_step = Guard.arm_step
    _interpolate = Guard._interpolate
    joint_rate = np.full(6, 27.)  # Historical comparison at 1.35 deg per 50 ms.
    settings = Settings()

    def __init__(self, ctrl, stage):
        self.c = ctrl
        ctrl.mode = 'pico'
        q, pivot = check_start(ctrl, stage)
        self.motion = Motion(ctrl.guard,ctrl.limits,q,pivot)
        self.toy = ToyFeedback(ctrl)
        self.pads = [ctrl.arms[0].links[i] for i in (9,11)]
        self.tips = metal_tips(stage)[:,:3]
        self.gap = float(ctrl.sent_gaps[0])
        self.path = list(self.trajectory(*self.motion.tool(0,q)[:2]))
        self.rows = []
        self.nominal_steps = []
        prev = ctrl.buffered()
        for angle,phase,p,r in self.path:
            point = prev.copy()
            point[0,:6] = self.motion.solve(0,prev[0,:6],p,r)
            ctrl.guard.segment(prev,point,'low nominal '+phase)
            self.nominal_steps.append(abs(point[0,:6]-prev[0,:6]))
            prev = point
        print('LOW_PREFLIGHT',len(self.path),flush=True)

    def step(self,dt):
        if self.toy.error:
            raise self.toy.error
        self.c.step(self.goals)

    def goals(self):
        c = self.c
        k = len(self.rows)
        angle,phase,p,r = self.path[k]
        if k==10:
            self.toy.verify_start(c.guard.table)
        self.last_goal = c.buffered()
        self.actual = c.actual
        q = self.arm_step(p,r)
        if q is None:
            raise RuntimeError('No feasible step')
        pt = np.array([[*q,self.gap]])
        c.guard.segment(self.last_goal,pt,'low step')
        c.guard.tracking(c.measured,pt)
        pair = c.arms[0].view.get_link_transforms()[0,self.pads]
        tips = pair[:,:3]+Rotation.from_quat(pair[:,3:]).apply(self.tips)
        tip = tips.mean(axis=0)
        if not np.isfinite(tip).all() or self.toy.status(c)['pads']:
            raise RuntimeError('Contact or invalid pad position')
        if phase!='setup' and (k==len(self.path)-1 or self.path[k+1][1]!=phase):
            np.testing.assert_allclose(tip,p,atol=.001,rtol=0)
        row = dict(tilt=angle, phase=phase, target_mm=((p-CENTER)*1000).tolist(),
                   tip_mm=((tip-CENTER)*1000).tolist(), joints=c.actual[0].tolist(),
                   tip_z_mm=((tips[:,2]-c.guard.table)*1000).tolist(),
                   joint_step_deg=float(np.max(abs(q-self.last_goal[0,:6]))))
        self.rows.append(row)
        c.pico = row
        c.goal[0] = q
        return (self.gap,)

    def report(self,out):
        results = {}
        for angle in ANGLES:
            data = {}
            for phase in ('center','X','Y','Z'):
                rows = [x for x in self.rows if x['phase']==phase and x['tilt']==angle]
                q = np.array([x['joints'] for x in rows])
                tips = np.array([x['tip_mm'] for x in rows])
                target = np.array([x['target_mm'] for x in rows])
                if phase=='center':
                    data[phase] = dict(q_deg=q[-1].tolist(),tip_z_mm=rows[-1]['tip_z_mm'])
                    continue
                axis = 'XYZ'.index(phase)
                cross = np.max(abs(np.delete(tips,axis,axis=1)))
                travel = tips[:,axis]
                err = np.linalg.norm(tips-target,axis=1)
                np.testing.assert_allclose([travel.min(),travel.max()],
                    [target[:,axis].min(),target[:,axis].max()],atol=1.,rtol=0)
                data[phase] = dict(travel_mm=[float(travel.min()),float(travel.max())],
                    joint_span_deg=np.ptp(q,axis=0).tolist(), min_j5=float(min(q[:,4])),
                    max_error_mm=float(max(err)),max_cross_mm=float(cross),
                    max_step_deg=max(x['joint_step_deg'] for x in rows),
                    lowest_finger_mm=min(min(x['tip_z_mm']) for x in rows))
            results[angle] = data
        c = self.c
        if c.bus.tick!=len(self.rows) or c.physics_steps!=c.bus.tick*sim.STEPS_PER_POINT:
            raise RuntimeError('Incomplete closed loop')
        report = dict(samples=len(self.rows),steps=c.physics_steps,
                      min_table_mm=float(1000*c.minimum[0]),results=results)
        (out/'low.json').write_text(json.dumps(report,indent=2))
        print('LOW_OK',c.bus.tick,c.physics_steps,flush=True)


def run(ctrl,context,timeline,loop,*,out):
    stage = context.get_stage()
    if os.getenv('PICO_IK') == 'endpoint':
        from sim_ros2.endpoint_compare import Endpoint
        test = Endpoint(ctrl,stage)
    elif os.getenv('PICO_IK') in ('inward', 'free-inward'):
        from sim_ros2.inward_compare import Inward, FreeInward
        case = FreeInward if os.getenv('PICO_IK') == 'free-inward' else Inward
        test = case(ctrl,stage)
    else:
        test = Test(ctrl,stage)
    loop.input_step,loop.pick = test.step,test.toy
    try:
        while len(test.rows)<len(test.path):
            loop.update()
        verify_links(ctrl,stage)
        test.report(out)
    finally:
        test.toy.events = None
        loop.input_step = loop.pick = loop.ctrl = None
