"""Offline right C6 trajectories from the 100 BeamCamera USD initial states."""
import argparse
from functools import lru_cache
import json
import os
from pathlib import Path
import numpy as np
from scipy.spatial.transform import Rotation, Slerp
from pxr import Usd, UsdGeom
from g6_clearance import JOINTS, ClearanceError, motor_gap
from sim_ros2 import pico_right as right
from sim_ros2.pico_motion import Motion

SCENES = Path(__file__).parent/'preview/beam_camera_100'
OUT = SCENES.parent/'pick_100'
HZ = 20
READY = .120


class Planner:
    def __init__(self):
        # Prepare only the fixed calibration and the original local shape bounds.
        # The actual start is read below from the exported scenes, not this seed.
        os.environ['PICO_IK'] = 'axes'
        source = Usd.Stage.Open(str(Path(__file__).with_name('flat_d455.usda')))
        self.guard = right.prepare(source)
        self.tips = right.metal_tips(source)
        self.rows = json.loads((SCENES/'poses.json').read_text())['poses']
        self.opened = .14499883449693463
        self.park, self.limits, self.rates = self.settings(Usd.Stage.Open(str(SCENES/'03.usda')))
        self.pivot = self.offset(self.opened)
        self.ik = Motion(self.guard, self.limits, self.park, self.pivot)
        self.home, self.down, _ = self.ik.tool(0, self.park)
        np.testing.assert_allclose(self.home, [-.030,-.338,1.020], atol=1e-6)
        np.testing.assert_allclose(self.down.as_matrix(),np.diag([1,-1,-1]),atol=1e-6)

    def settings(self, stage):
        def read(name, key):
            return stage.GetPrimAtPath('/World/RightArm/joints/'+name).GetAttribute(key).Get()
        arr = np.array([[read(j,k) for k in ('drive:angular:physics:targetPosition',
                        'physics:lowerLimit','physics:upperLimit','physxJoint:maxJointVelocity')]
                        for j in JOINTS[1:7]])
        drive = np.deg2rad([read(j,'drive:angular:physics:targetPosition') for j in JOINTS[8::2]])
        np.testing.assert_allclose(motor_gap(drive),self.opened,atol=1e-6)
        return arr[:,0],arr[None,:,1:3].round(2),arr[:,3]

    @lru_cache(maxsize=2048)
    def offset(self, w):
        g = self.guard
        f = g.forward(g.angles(np.array([[*self.park,w]])))[0]
        return np.linalg.solve(f[7],np.r_[right.midpoint(f,self.tips),1.])

    def scene(self, row):
        stage = Usd.Stage.Open(str(SCENES/row['usd']))
        for actual,shared in zip(self.settings(stage),(self.park,self.limits,self.rates)):
            np.testing.assert_array_equal(actual,shared)
        cache = UsdGeom.XformCache()
        def world(path):
            return np.array(cache.GetLocalToWorldTransform(stage.GetPrimAtPath(path))).T
        body = world('/World/YellowToy')
        goal = world('/World/PaperGoal')[:3,3]
        np.testing.assert_allclose(world('/World/RightArm/G6_base'),self.guard.pre[0,0],atol=1.e-6)
        np.testing.assert_allclose(body[:3,3]*1000,[row['x_mm'],row['y_mm'],847],atol=1e-4)
        yaw = Rotation.from_euler('z',row['edge_deg'],degrees=True)
        sign = 1 if row['head']=='left' else -1
        np.testing.assert_allclose(body[:3,0],sign*yaw.apply([1,0,0]),atol=1e-6)
        assert (body[2,2]>0)==(row['face']=='up')
        return body, goal, yaw

    def solve(self, row, pitch, x_mm, z_mm, width_mm):
        body,goal,yaw = self.scene(row)
        # Jaw symmetry avoids a 180-degree wrist turn when the toy is reversed.
        # Local X always points to the feet. The displacement in Z is world-up
        # for both prone and supine placements.
        rot = yaw*Rotation.from_euler('y',-pitch,degrees=True)*self.down
        pick = body[:3,3]-body[:3,0]*(x_mm/1000)+np.array([0.,0.,z_mm/1000])
        drop = pick+np.r_[goal[:2]-body[:2,3],0.]
        rise = np.array([0.,0.,.085])
        gap = width_mm/1000
        q, pos, angle, w = self.park, self.home, self.down, self.opened
        prev = np.array([[*q,w]])
        pts = []
        rates = np.zeros(6)
        table = float('inf')
        max_err = 0.
        def leg(phase,n,end,orientation,opening):
            nonlocal q,pos,angle,w,prev,rates,table,max_err
            t = np.arange(1,n+1,dtype=float)/n
            eased = t**3*(10-15*t+6*t*t)
            arc = Slerp([0,1],Rotation.concatenate([angle,orientation]))(eased)
            for k,a in enumerate(eased):
                r = arc[k]
                dest = pos+(end-pos)*a
                width = float(w+(opening-w)*a)
                pivot = dest+r.apply((self.pivot-self.offset(width))[:3])
                q = self.ik.solve(0,q,pivot,r)
                pt = np.array([[*q,width]])
                rates = np.maximum(rates,abs(q-prev[0,:6])*HZ)
                if (rates>self.rates).any():
                    raise ClearanceError(phase+' velocity')
                g = self.guard
                g.segment(prev,pt,phase)
                links = g.forward(g.angles(pt))
                tip = right.midpoint(links[0],self.tips)
                max_err = max(max_err,np.linalg.norm(tip-dest))
                table = min(table,float(g.distances(*g.boxes(links))[0].min()))
                pts.append(dict(issue_ms=50*(len(pts)+1),phase=phase,joints_deg=q.tolist(),
                                gap_mm=width*1000,tip_world_mm=(tip*1000).tolist()))
                prev = pt
            pos,angle,w = end,orientation,opening

        leg('settle',20,pos,angle,w)
        leg('approach',120,pick+rise,rot,w)
        leg('descend',108,pick,rot,READY)
        leg('close',80,pick,rot,.088)
        leg('close',150,pick,rot,gap)
        leg('grip',24,pick,rot,gap)
        leg('lift',40,pick+[0,0,.015],rot,gap)
        leg('lift',20,pos,rot,gap)
        leg('lift',94,pick+rise,rot,gap)
        leg('carry',400,drop+rise,rot,gap)
        leg('lower',108,drop,rot,gap)
        leg('lower',12,drop,rot,gap)
        leg('open',80,drop,rot,.088)
        leg('open',80,drop,rot,READY)
        leg('retreat',108,drop+rise,rot,self.opened)
        # The face-down model rests on its two elastic head caps. Let them
        # relax under friction after withdrawal, with the arm stationary.
        if row['face']=='down':
            leg('recover', 400, pos,rot,w)
        leg('rest',32,pos,rot,w)
        if max_err>1.1e-6:
            raise ClearanceError('tip target mismatch')
        return dict(simulation_only=True,session='beam-%03d'%row['id'],arm='right',
                    scene=row['usd'],control_hz=HZ,physics_hz=240,render_hz=60,
                    initial_q_deg=self.park.tolist(),initial_gap_mm=1000*self.opened,
                    start_mm=(body[:3,3]*1000).tolist(),goal_mm=(goal*1000).tolist(),
                    pick_mm=(pick*1000).tolist(),release_mm=(drop*1000).tolist(),
                    pitch_deg=pitch,edge_deg=row['edge_deg'],head_offset_mm=x_mm,
                    height_offset_mm=z_mm,grip_gap_mm=width_mm,
                    max_ik_error_mm=1000*max_err,min_table_mm=1000*table,
                    peak_deg_s=rates.tolist(),points=pts)


def load_settings():
    """Selected parameters for each layout, with no joint samples cached."""
    groups = json.loads(Path(__file__).with_name('pick_settings.json').read_text())
    by_id = {}
    for group in groups:
        for i in group['ids']:
            if i in by_id:
                raise ValueError(f'Duplicate scene {i}')
            by_id[i] = group
    if set(by_id) != set(range(1, 101)):
        raise ValueError('Expected settings for scenes 1 through 100')
    return by_id


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('ids', nargs='+', type=int)
    parser.add_argument('--out', type=Path, default=OUT)
    parser.add_argument('--pitch', type=float)
    parser.add_argument('--offset', type=float)
    parser.add_argument('--height', type=float)
    parser.add_argument('--gap', type=float)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    settings = load_settings()
    planner = Planner()
    for i in args.ids:
        params = settings[i]
        row = planner.rows[i-1]
        assert row['id'] == i
        d = planner.solve(row,
            args.pitch if args.pitch is not None else params['pitch_deg'],
            args.offset if args.offset is not None else params['head_offset_mm'],
            args.height if args.height is not None else params['height_offset_mm'],
            args.gap if args.gap is not None else params['grip_gap_mm'])
        dest = args.out / f'{i:02}.json'
        tmp = dest.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, separators=(',', ':'), allow_nan=False))
        tmp.replace(dest)
        print('PLAN', i, len(d['points']), d['pitch_deg'], round(d['min_table_mm'], 2), flush=True)
