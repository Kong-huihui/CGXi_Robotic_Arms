"""World-vertical lift. Each approved start requires its own single session."""
import ctypes as ct
import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from clearance import read_pose
from drive import Drive, Point
from read_pose import Vec, check
from trial import BASELINE, PERIOD, Guard, validate_start, vector

START = np.array([53.949096, -39.407059, 99.272157, 305.954221, 35.653983, -100.227029])
STOPPED = np.array([48.230155, -40.007574, 99.44872, 305.720695, 41.352095, -99.405376])
GOAL_TIP = np.array([254.7987468312285, -529.2165857686025, 910.9018362825209])
SECOND_STOP = np.array([47.286703, -40.101987, 99.475754, 305.698839, 42.292886, -99.288681])
# Explicit selection only, never infer a restart from measured joint values.
STARTS = ((START, 30., "lift_ik.json", "lift_start.json"),
          (STOPPED, 20.3892, "final_ik.json", "lift_after_stop.json"),
          (SECOND_STOP, 18.8010, "second_stop_ik.json", "final_after_stop.json"))
# Row 3 of the measured base-to-world rotation. Base Z is almost horizontal.
UP = np.array([-.9996336093427762, 0., -.027067454116221003])
HEIGHT, SPEED, ACC = 30., 15., 30.  # mm, mm/s, mm/s^2
STEP, PAD = .25, .1  # mm between IK checks, extra degrees about each joint
N = int(HEIGHT/STEP)
DATA = Path(__file__).with_name("validation")


def tcp_limits(reader):
    values = []
    for mode in (1, 2):
        row = (ct.c_double*10)()
        check(reader.sdk.cr_cfg_safety_limit_para_get, reader.handle, mode, row)
        values.append(list(row))
    return values


def inverse_path(reader, q, start, target):
    # Only the SDK math functions. No path download or control request.
    path = [q]
    for i in range(1, N+1):
        pose = start + (target-start)*(i/N)
        new, fk = Vec(), Vec()
        check(reader.sdk.cr_kineInverse, reader.handle, Vec(*pose), Vec(*path[-1]), new)
        check(reader.sdk.cr_kineForward, reader.handle, new, fk)
        if np.max(abs(vector(fk)-pose)) > .0001:
            raise ValueError("SDK inverse/forward mismatch")
        path.append(vector(new))
    return np.array(path)


def flange(model, point):
    return model.forward(model.angles(point))[0,6]


def angle_error(rotation):
    return float(np.rad2deg(Rotation.from_matrix(rotation).magnitude()))


def prepare_lift(stage, record, status, reader=None, *, stop=0):
    q = validate_start(record, status, live=True)
    if type(stop) is not int or stop not in (0,1,2):
        raise ValueError("unknown lift origin")
    approved, length, fixture, _ = STARTS[stop]
    if np.max(abs(q-approved)) > .005 or status["speed"] != 15 or any(record["offset"]):
        raise ValueError("outside the approved lift start, speed setting or TCP")
    models, origin, tip = read_pose(stage, record)
    base = models[0].pre[0,0]
    # A separately authorized move from the measured stop always ends at the
    # original absolute point. Never add another 30 mm to a partial lift.
    displacement = GOAL_TIP-tip if stop else np.array([0.,0.,HEIGHT])
    if (np.max(abs(base[2,:3]-UP)) > 1e-9
            or np.linalg.norm(tip+displacement-GOAL_TIP) > .1
            or np.linalg.norm(displacement[:2]) > .05
            or abs(displacement[2]-length) > .05):
        raise ValueError("calibrated vertical or initial fingertip position changed")
    start = vector(record["flange_mm_deg"])
    target = start.copy()
    target[:3] += base[:3,:3].T @ displacement
    initial = flange(models[0], origin)
    if angle_error(base[:3,:3] @ Rotation.from_rotvec(start[3:], degrees=True).as_matrix()
                   @ initial[:3,:3].T) > .001:
        raise ValueError("TCP rotation convention or calibration mismatch")
    reference = json.loads((DATA/fixture).read_text())
    # No drive may be built from an offline fixture.
    path = inverse_path(reader, q, start, target) if reader is not None else np.array(reference["q"])
    limits = tcp_limits(reader) if reader is not None else reference["limits"]
    if (np.shape(limits) != (2,10) or not np.isfinite(limits).all()
            or any(x[0] < SPEED or x[2] < 4*SPEED for x in limits)):
        raise ValueError("invalid normal or reduced TCP/elbow limits")
    if (path.shape != (N+1,6) or not np.isfinite(path).all()
            or np.max(abs(path[0]-q)) > 1e-7
            or np.max(abs(path-reference["q"])) > .02
            or np.max(abs(np.diff(path, axis=0))) > .65*displacement[2]/N):
        raise ValueError("unexpected lift IK branch or discontinuity")
    bounds = np.array(status["limits"], float)
    if (bounds.shape != (2,6,3) or not np.isfinite(bounds).all()
            or (bounds[:,:,0] < SPEED*.65).any()
            or (bounds[:,:,1] >= path.min(axis=0)-PAD).any()
            or (bounds[:,:,2] <= path.max(axis=0)+PAD).any()):
        raise ValueError("lift exceeds joint limits")
    points = np.tile(origin, (N+1,1,1))
    points[:,0,:6] = path
    # Independently verify every IK sample against the actual cabinet DH and
    # check the entire interval of every joint, including margin on both sides.
    lowest = np.inf
    bounds = []
    # A full frame can span multiple IK intervals. Pre-certify every joint
    # combination in overlapping boxes covering that travel. Each box is
    # convex, so two validated endpoints certify their whole interpolation.
    reach = int(np.ceil((SPEED*PERIOD+.15)*N/displacement[2]))
    for j in range(N):
        window = points[max(0,j-reach):j+2+reach]
        lo, hi = window.min(axis=0), window.max(axis=0)
        lo[0,:6] -= PAD
        hi[0,:6] += PAD
        bounds.append((lo,hi))
    floors = np.full(N,np.inf)
    for model in models:
        for i, (a,b) in enumerate(zip(points,points[1:]), 1):
            fk = model.forward(model.angles(b))[0]
            delta = (fk[6,:3,3]-initial[:3,3])*1000
            if (np.linalg.norm(delta-displacement*(i/N)) > .001
                    or angle_error(fk[6,:3,:3] @ initial[:3,:3].T) > .001):
                raise ValueError("DH check failed on vertical path")
            model.segment(a, b, "vertical lift")
            lo, hi = np.minimum(a,b), np.maximum(a,b)
            lo[0,:6] -= PAD
            hi[0,:6] += PAD
            x,y = model.angles(lo), model.angles(hi)
            frames = model.forward((x+y)/2)
            c,h = model.boxes(frames)
            pad = model.radii @ (abs(y-x)/2)[...,None]
            table, pair = model.distances(c,h+pad)
            model._require(table,pair,"lift envelope")
            model.check_self(frames,c,h+pad,pad,"lift envelope")
            lowest = min(lowest, table.min()*1000)
            lo,hi = bounds[i-1]
            x,y = model.angles(lo), model.angles(hi)
            frames = model.forward((x+y)/2)
            c,h = model.boxes(frames)
            pad = model.radii @ (abs(y-x)/2)[...,None]
            table,pair = model.distances(c,h+pad)
            model._require(table,pair,"feedback envelope")
            model.check_self(frames,c,h+pad,pad,"feedback envelope")
            floors[i-1] = min(floors[i-1],table.min()*1000)
    summary = dict(start_deg=q.tolist(), goal_deg=path[-1].tolist(), start_tip_mm=tip.tolist(),
                   goal_tip_mm=(tip+displacement).tolist(), gap_mm=origin[0,6]*1000,
                   start_tcp=start.tolist(), goal_tcp=target.tolist(), checked_segments=N,
                   envelope_table_mm=float(lowest), margin_deg=PAD, speed_mm_s=SPEED,
                   acceleration_mm_s2=ACC, tcp_limits=limits, start_id=stop,
                   feedback_envelope_table_mm=float(floors.min()))
    return LiftGuard(models, points, status, start, target, initial, tip, reader,
                     displacement, stop, bounds, floors), summary


class LiftGuard(Guard):
    max_frames = 440  # 22 s including settlement, no automatic continuation
    prefetch_during_motion = True

    def __init__(self, models, points, status, start, target, initial, tip, reader,
                 displacement, stop, bounds, floors):
        super().__init__(models, points[0], points[-1], status)
        self.reader, self.points, self.initial = reader, points, initial
        self.start_tcp, self.target_tcp = start, target
        self.tip_start = tip
        self.displacement, self.stop = displacement, stop
        self.bounds, self.floors = bounds, floors
        self.tip_offset = initial[:3,:3].T @ (tip - initial[:3,3]*1000)
        self.height = self.progress = 0.
        self.progress_index = BASELINE

    def track(self, row, point):
        q = point[0,:6]
        tcp = vector(row["tcp_mm_deg"])
        fk = flange(self.models[0], point)
        rot = fk[:3,:3]
        offset = rot @ self.tip_offset
        delta = fk[:3,3]*1000 + offset - self.tip_start
        z = float(delta[2])
        angle = angle_error(rot @ self.initial[:3,:3].T)
        base = self.models[0].pre[0,0]
        reported = base[:3,:3] @ tcp[:3] + base[:3,3]*1000
        reported_rot = base[:3,:3] @ Rotation.from_rotvec(tcp[3:],degrees=True).as_matrix()
        if (np.linalg.norm(reported-fk[:3,3]*1000) > .1
                or angle_error(reported_rot @ rot.T) > .03):
            raise ValueError("TCP disagrees with DH during lift")
        distance = self.displacement[2]
        if (np.linalg.norm(delta[:2]) > .5 or angle > .08 or not -.08 <= z <= distance+.12
                or z < self.height-.08 or z-self.height > SPEED*PERIOD+.15
                or np.max(abs(q-self.previous[0,:6])) > .65*SPEED*PERIOD+.08):
            raise ValueError(f"lift departed from checked vertical at {delta.tolist()} mm")
        s = np.clip(z*N/distance, 0., N)
        j = min(int(s), N-1)
        a,b = self.points[j:j+2]
        error = float(np.max(abs(q-(a+(b-a)*(s-j))[0,:6])))
        if error > .075:
            raise ValueError(f"lift joint path deviation {error:.5f} deg")
        if self.acknowledged and not self.in_motion and z > .05:
            raise ValueError("movement without active RPC state")
        if self.acknowledged and z >= self.progress+.05:
            self.progress, self.progress_index = z, self.index
        if self.acknowledged and z < distance-.12 and self.index-self.progress_index >= 16:
            raise TimeoutError("no upward progress")
        if self.finished and np.linalg.norm(delta-self.displacement) > .15:
            raise ValueError("lift stopped short of target")
        lo,hi = self.bounds[j]
        # Both the measured segment and the segment to b must fit the same
        # certified box. Never substitute the box for the actual pose checks.
        if (np.minimum(np.minimum(self.previous,point),b) < lo).any() or (
                np.maximum(np.maximum(self.previous,point),b) > hi).any():
            raise ValueError("outside verified feedback envelope")
        low = self.floors[j]
        self.height = z
        return dict(table_mm=float(low), tip_delta_mm=delta.tolist(),
                    angle_error_deg=angle, path_error_deg=error)


class LiftDrive(Drive):
    def submit(self, goal):
        g = self.guard
        if (not isinstance(g, LiftGuard) or g.reader is not self.reader or g.reader is None
                or self.requested or g.failed or not g.attempted or g.index != BASELINE
                or np.max(abs(g.previous[0,:6]-STARTS[g.stop][0])) > .01
                or np.max(abs(vector(goal)-g.end[0,:6])) > 1e-9):
            raise ValueError("unverified or repeated lift")
        move = GOAL_TIP-g.tip_start if g.stop else np.array([0.,0.,HEIGHT])
        expected = g.models[0].pre[0,0,:3,:3].T @ move
        if (np.linalg.norm(move[:2]) > .05 or abs(move[2]-STARTS[g.stop][1]) > .05
                or np.max(abs(vector(g.target_tcp)-vector(g.start_tcp)-np.r_[expected,0,0,0])) > 1e-8):
            raise ValueError("unverified or repeated lift")
        p = Point()
        p.pose[:] = g.target_tcp
        p.jointpos[:] = goal
        p.tcpID = -1
        p.coordinateType = 0  # baseCoordinate. Zero offset verified above.
        p.speed[:] = [SPEED]*6
        p.acc[:] = [ACC]*6
        p.jerk[:] = [60.]*6
        p.motiontriggerMode = 1
        send = self.reader.sdk.cr_move_line
        send.argtypes = [ct.c_int, Point, ct.c_int]
        self.requested = True
        check(send, self.reader.handle, p, 0)

    def verify_endpoint(self):
        super().verify_endpoint()
        point = self.guard.end.copy()
        point[0,:6] = self.end_readback["q_deg"]
        self.end_readback.update(self.guard.track(self.end_readback, point))
