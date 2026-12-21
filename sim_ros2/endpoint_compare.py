"""Offline endpoint-only reaching. Never imports a cabinet adapter."""
import json
import numpy as np
from scipy.optimize import minimize
from scipy.spatial.transform import Rotation

import g6_live as sim
from sim_ros2.low_compare import Test, ORIGIN
from sim_ros2.pico_motion import free_ik


def endpoint(motion, start, target):
    """Choose a feasible IK branch favouring the shortest largest joint travel."""
    origin = motion.tool(0, start)[0]
    seed = start.copy()
    for p in np.linspace(origin,target,81)[1:]:
        seed, _ = free_ik(motion,seed,p)
    def err(x):
        return 1000*(motion.tool(0,x[:6])[0]-target)
    result = minimize(lambda x:x[6]+.0001*np.sum((x[:6]-start)**2),
                      np.r_[seed, max(abs(seed-start))], method='SLSQP',
                      bounds=[*motion.limits[0],(0,360)],
                      constraints=[dict(type='eq',fun=err),
                                   dict(type='ineq',fun=lambda x:x[6]-abs(x[:6]-start))],
                      options={'ftol':1.e-9,'maxiter':200})
    if not result.success or np.linalg.norm(err(result.x))>.001:
        raise ValueError('Unresolved endpoint')
    return result.x[:6]


def joint_path(a,b):
    # Symmetric ramp and cruise, leaving feedback margin within 1.35 deg/tick.
    count = max(12, int(np.ceil(max(abs(b-a))/1.24))+5)
    i = np.arange(count)+.5
    weights = np.minimum(1., np.minimum(i,count-i)/5.)
    for u in np.cumsum(weights)/weights.sum():
        yield a+(b-a)*u
    for _ in range(16):
        yield b


class Endpoint(Test):
    def trajectory(self,pos,rot):
        self.initial_rot = rot
        previous = ORIGIN
        for level,base in enumerate((pos,np.array([pos[0],pos[1],.900]))):
            start = self.motion.solve(0,previous,base,rot)
            for q in joint_path(previous,start):
                yield 0,'setup',*self.motion.tool(0,q)[:2]
            for distance in (200,400):
                xyz = base+[0,distance/1000,0]
                for mode in ('fixed','free'):
                    end = (self.motion.solve(0,start,xyz,rot) if mode=='fixed'
                           else endpoint(self.motion,start,xyz))
                    label = f'{level}-{distance}-{mode}'
                    for a,b,direction in ((start,end,'in'),(end,start,'return')):
                        for q in joint_path(a,b):
                            yield 0,label+direction,*self.motion.tool(0,q)[:2]
            previous = start

    def goals(self):
        gaps = super().goals()
        arm = self.c.arms[0]
        pose = arm.view.get_link_transforms()[0,arm.links[7]]
        turn = Rotation.from_quat(pose[3:])*self.initial_rot.inv()
        self.rows[-1]['rotation_deg'] = float(np.degrees(turn.magnitude()))
        return gaps

    def report(self,out):
        c = self.c
        if c.bus.tick!=len(self.rows) or c.physics_steps!=c.bus.tick*sim.STEPS_PER_POINT:
            raise RuntimeError('Incomplete closed loop')
        trials = []
        for phase in dict.fromkeys(row['phase'] for row in self.rows if row['phase'].endswith('in')):
            rows = [r for r in self.rows if r['phase']==phase]
            start = np.array(rows[0]['tip_mm'])
            goal = np.array(rows[-1]['target_mm'])
            tip = np.array([r['tip_mm'] for r in rows])
            error = np.linalg.norm(tip-goal,axis=1)
            if max(error[-5:])>.5:
                raise RuntimeError('Endpoint not settled')
            reached = int(np.flatnonzero(error>.5)[-1])+1
            trials.append(dict(phase=phase,height_mm=start[2]+100,
                time_to_half_mm_s=reached*sim.CONTROL_PERIOD,
                end_error_mm=error[-1],delta_mm=(tip[-1]-start).tolist(),
                peak_side_mm=max(abs(tip[:,0]-start[0])),
                max_rise_mm=max(tip[:,2]-start[2]),
                min_tip_height_mm=min(min(r['tip_z_mm']) for r in rows),
                rotation_deg=rows[-1]['rotation_deg'],
                fingertip_height_difference_mm=abs(np.diff(rows[-1]['tip_z_mm'])[0]),
                max_step_deg=max(r['joint_step_deg'] for r in rows)))
        summary=dict(points=c.bus.tick,physics_steps=c.physics_steps,
                     min_table_mm=float(1000*c.minimum[0]),trials=trials)
        (out/'endpoint.json').write_text(json.dumps(summary,indent=2))
        print('ENDPOINT_OK',len(trials),flush=True)
