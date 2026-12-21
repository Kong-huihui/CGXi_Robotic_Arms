"""Isolated +Y strokes. Speeds refer to tip targets after any hand scaling."""
import json
import numpy as np

from sim_ros2.low_compare import Test, ease
from sim_ros2.pico_motion import free_ik
import g6_live as sim

STROKES = ((400,75),(400,300),(200,300))


class Inward(Test):
    @staticmethod
    def trajectory(pos, rot):
        # Move down between trials only. Retain the recorded wrist rotation.
        previous = pos
        for level, base in enumerate((pos, np.array([pos[0],pos[1],.900]))):
            for u in ease(50):
                yield 0,'setup',previous+(base-previous)*u,rot
            for _ in range(20):
                yield 0,'setup',base,rot
            for distance, speed in STROKES:
                label = f'{level}-{distance}-{speed}'
                end = base + [0,distance/1000,0]
                for a,b,phase in ((base,end,'in'),(end,base,'return')):
                    for u in ease(round(1.5*distance*sim.CONTROL_HZ/speed)):
                        yield 0,label+phase,a+(b-a)*u,rot
                    for _ in range(80 if speed>100 else 18):
                        yield 0,label+phase,b,rot
            previous = base

    def report(self,out):
        c = self.c
        if c.bus.tick!=len(self.rows) or c.physics_steps!=c.bus.tick*sim.STEPS_PER_POINT:
            raise RuntimeError('Incomplete closed loop')
        stats = []
        for level in (0,1):
            for distance,speed in STROKES:
                phase = f'{level}-{distance}-{speed}in'
                indices = [i for i,r in enumerate(self.rows) if r['phase']==phase]
                segment = self.rows[indices[0]-1:indices[-1]+1]
                targets = np.array([r['target_mm'] for r in segment])
                tips = np.array([r['tip_mm'] for r in segment])-targets[0]
                y = targets[:,1]-targets[0,1]
                end = int(np.flatnonzero(y>=distance-.001)[0])
                demand = np.array(self.nominal_steps)[indices]
                reached = np.flatnonzero(abs(tips[:,1]-distance)>.5)
                settle = max(0, int(reached[-1])+1-end)
                np.testing.assert_allclose(tips[-1],[0,distance,0],rtol=0,atol=.5)
                np.testing.assert_allclose(targets[:,[0,2]]-targets[0,[0,2]],0,atol=1e-7)
                stats.append(dict(phase=phase,height_mm=100+targets[0,2],travel_mm=distance,
                    peak_target_mm_s=speed,peak_required_deg_s=demand.max()*sim.CONTROL_HZ,
                    peak_joint=int(demand.max(0).argmax())+1,
                    over_budget_frames=int(np.sum(demand.max(1)>self.joint_rate[0]*sim.CONTROL_PERIOD)),
                    peak_lag_mm=max(y-tips[:,1]),at_end_mm=tips[end,1],
                    settled_mm=tips[-1,1],catchup_s=settle*sim.CONTROL_PERIOD,
                    max_side_mm=max(abs(tips[:,0])),max_height_error_mm=max(abs(tips[:,2]))))
        report = dict(points=c.bus.tick,steps=c.physics_steps,table_min_mm=float(c.minimum[0]*1000),
                      trials=stats)
        (out/'inward.json').write_text(json.dumps(report,indent=2))
        print('INWARD_OK',c.bus.tick,c.physics_steps,flush=True)


class FreeInward(Inward):
    def trajectory(self, pos, rot):
        # Compute a position-only solution along a fine grid. Replay the
        # resulting wrist motion in both directions through the same arm_step.
        from sim_ros2.low_compare import ORIGIN
        from scipy.spatial.transform import Rotation, Slerp
        self.initial_rot = rot
        reference = None
        q = ORIGIN.copy()
        for tilt, phase, xyz, r in super().trajectory(pos, rot):
            if phase == 'setup':
                base = xyz.copy()
                q = self.motion.solve(0, q, base, r)
                reference = None
                yield tilt, phase, xyz, r
                continue
            if reference is None:
                knots = np.arange(401) / 1000
                turns = [r]
                cursor = q.copy()
                for d in knots[1:]:
                    cursor, turn = free_ik(self.motion, cursor, base+[0., d, 0.])
                    turns.append(turn)
                reference = Slerp(knots, Rotation.concatenate(turns))
            distance = xyz[1]-base[1]
            assert -1e-10 <= distance <= .4000000001
            yield tilt, phase, xyz, reference(np.clip(distance, 0., .4))

    def goals(self):
        from scipy.spatial.transform import Rotation
        result = super().goals()
        arm = self.c.arms[0]
        pose = arm.view.get_link_transforms()[0,arm.links[7]]
        turn = Rotation.from_quat(pose[3:])*self.initial_rot.inv()
        row = self.rows[-1]
        row['rotation_deg'] = float(np.degrees(turn.magnitude()))
        row['tilt_deg'] = float(np.degrees(np.arccos(np.clip(turn.as_matrix()[2,2],-1,1))))
        return result
