"""Simulation only. Two closed-loop runs of the same near-singular C6 excerpt."""
import json
import math
import os
from pathlib import Path

import numpy as np
from scipy.optimize import lsq_linear
from scipy.spatial.transform import Rotation, Slerp

import g6_live as sim
from pico_guard import Guard
from pico_settings import Settings
from sim_ros2.pico_motion import Motion
from sim_ros2.pico_right import check_start, verify_links, ToyFeedback


def damped(motion, previous, actual, target, rotation, step):
    """Bounded least squares in radians, with independent XYZ increments."""
    p, r, links = motion.tool(0, previous)
    joints = links[:6] @ motion.guard.pre[0, 1:7]
    axes = joints[:, :3, 2]
    jac = np.vstack((np.cross(axes, p-joints[:, :3, 3]).T, axes.T))
    shift = np.clip(target-p, -.005, .005)
    turn = (rotation*r.inv()).as_rotvec()
    # Metres per radian for orientation residuals and joint damping.
    weight = np.array([1., 1., 1., .35, .35, .35])
    matrix = np.vstack((weight[:, None]*jac, .025*np.eye(6)))
    rhs = np.r_[weight*np.r_[shift, turn], np.zeros(6)]
    low, high = motion.limits[0].T
    lo = np.maximum(low, np.maximum(previous, actual)-step)
    hi = np.minimum(high, np.minimum(previous, actual)+step)
    if (lo >= hi).any():
        raise RuntimeError("Empty joint step interval")
    solution = lsq_linear(matrix, rhs, bounds=np.deg2rad([lo-previous, hi-previous]), method="bvls")
    if not solution.success or not np.isfinite(solution.x).all():
        raise RuntimeError("Invalid damped IK step")
    return previous + np.rad2deg(solution.x)


class Comparison:
    # Use the original planning methods with simulated measurements only.
    arm_step = Guard.arm_step
    _interpolate = Guard._interpolate
    settings = Settings()
    joint_rate = np.full(6, 27.)  # Historical comparison at 1.35 deg per 50 ms.

    def __init__(self, ctrl, stage):
        self.ctrl = ctrl
        ctrl.mode = "pico"
        expected, offset = check_start(ctrl, stage)
        self.motion = Motion(ctrl.guard, ctrl.limits, expected, offset)
        self.toy = ToyFeedback(ctrl)
        data = json.loads(Path(__file__).with_name("ik_sample.json").read_text())
        self.ready = np.array([*data["initial_deg"], data["gap_mm"]/1000])
        self.home, initial, _ = self.motion.tool(0, self.ready[:6])
        recorded_origin = self.home.copy()
        self.show_ready = os.getenv("PICO_IK") == "ready"
        attitude = initial
        if self.show_ready:
            self.home = np.array([.100, -.400, 1.000])
            attitude = Rotation.from_matrix(np.diag([1., -1., -1.]))
            self.ready[:6] = self.motion.solve(0, self.ready[:6], self.home, attitude)
            self.check_reach()
        elif os.getenv("PICO_IK") == "tilt":
            # Change orientation, then recover the exact same reference TCP.
            seed = self.ready[:6].copy()
            seed[4] += 20.
            attitude = self.motion.tool(0, seed)[1]
            self.ready[:6] = self.motion.solve(0, seed, self.home, attitude)
            np.testing.assert_allclose(self.motion.tool(0, self.ready[:6])[0], self.home, atol=1e-6)
        samples = np.asarray(data["samples"])
        interp = Slerp(samples[:, 0], Rotation.from_quat(samples[:, 4:]))
        self.end = math.ceil(samples[-1, 0]*sim.CONTROL_HZ)
        self.targets = []
        for k in range(self.end+1+sim.CONTROL_HZ):
            t = min(k*sim.CONTROL_PERIOD, samples[-1, 0])
            pos = np.array([np.interp(t, samples[:, 0], c) for c in samples[:, 1:4].T])
            self.targets.append((pos+(self.home-recorded_origin), interp(t)*initial.inv()*attitude))
        self.results = {"Original": [], "Damped": []}
        self.phase = "Approach"
        self.k = 0
        self.start = ctrl.buffered()[0]
        self.length = max(60, math.ceil(np.max(1.5*abs(self.ready[:6]-self.start[:6])
                                                / (ctrl.speed[0]*sim.CONTROL_PERIOD))))
        ctrl.guard.segment(self.start[None], self.ready[None], "IK approach")
        self.complete = False

    def check_reach(self):
        # Independent rays from the nominal pose, never execution commands.
        for axis in np.vstack((np.eye(3), -np.eye(3))):
            prev = self.ready.copy()
            for k in range(1, 21):
                pt = prev.copy()
                pt[:6] = self.motion.solve(0, prev[:6], self.home+.005*k*axis,
                                           Rotation.from_matrix(np.diag([1., -1., -1.])))
                self.ctrl.guard.segment(prev[None], pt[None], "ready pose reach")
                prev = pt
        print("IK_READY_REACH_OK", self.ready.tolist(), flush=True)

    def step(self, dt):
        if self.toy.error:
            raise self.toy.error
        self.ctrl.step(self.goals)

    def goals(self):
        c = self.ctrl
        self.last_goal = c.buffered()
        self.actual = c.actual
        prev = self.last_goal[0,:6]
        measured = self.actual[0]
        info = dict(phase=self.phase, frame=self.k)
        if self.phase in ("Approach", "Return", "Show ready"):
            u = min(1., (self.k+1)/self.length)
            pt = self.start + (self.ready-self.start)*u*u*(3.-2.*u)
            self.k += 1
            if self.k == self.length+12:
                np.testing.assert_allclose(measured, self.ready[:6], atol=.2, rtol=0)
                self.toy.verify_start(c.guard.table)
                self.phase = {"Approach":"Original", "Return":"Damped", "Show ready":"Settle"}[self.phase]
                self.k = 0
        elif self.phase in self.results:
            pos, rot = self.targets[self.k]
            p, r, _ = self.motion.tool(0, measured)
            step = self.joint_rate*sim.CONTROL_PERIOD
            if self.phase == "Original":
                q = self.arm_step(pos, rot)
                if q is None:
                    q = prev
            else:
                q = damped(self.motion, prev, measured, pos, rot, step)
            if (np.any(abs(q-prev)>step+1e-8) or np.any(abs(q-measured)>step+1e-8)
                    or not np.isfinite(q).all()):
                raise ValueError("Invalid IK comparison step")
            pt = np.r_[q, self.ready[6]]
            info.update(target_mm=((pos-self.home)*1000).tolist(),
                        tip_mm=((p-self.home)*1000).tolist(),
                        error_mm=((pos-p)*1000).tolist(),
                        angle_deg=float(np.degrees((rot*r.inv()).magnitude())),
                        q_deg=measured.tolist())
            self.results[self.phase].append(info)
            self.k += 1
            if self.k == len(self.targets):
                if self.phase == "Original" or self.show_ready:
                    self.phase = "Return" if self.phase == "Original" else "Show ready"
                    self.k, self.length = 0, 50
                    self.start = pt
                    c.guard.segment(pt[None], self.ready[None], "IK return")
                else:
                    self.phase, self.k = "Settle", 0
        else:
            pt = self.last_goal[0]
            self.k += 1
            self.complete = self.k >= 8
        if self.toy.status(c)["pads"]:
            raise RuntimeError("Unexpected toy contact")
        c.guard.tracking(c.measured, pt[None])
        c.guard.segment(self.last_goal, pt[None], "IK command")
        c.goal[0] = pt[:6]
        c.pico = info
        return (pt[6],)

    def report(self, stage, out):
        c = self.ctrl
        verify_links(c, stage)
        if c.bus.tick != c.control_points or c.physics_steps != c.control_points*sim.STEPS_PER_POINT:
            raise RuntimeError("Incomplete ROS exchange")
        result = dict(points=c.control_points, steps=c.physics_steps, initial_deg=self.ready[:6].tolist(),
                      min_table_mm=float(c.minimum[0]*1000), end_frame=self.end)
        for name, rows in self.results.items():
            assert len(rows) == len(self.targets)
            result[name] = dict(end=rows[self.end], hold=rows[-1],
                                rms_mm=np.sqrt(np.mean(np.square(
                                    [v["error_mm"] for v in rows[:self.end+1]]), axis=0)).tolist())
        (out/"comparison.json").write_text(json.dumps(result, indent=2))
        print("IK_COMPARE_OK", json.dumps(result), flush=True)


def run(ctrl, context, timeline, loop, *, out):
    stage = context.get_stage()
    demo = Comparison(ctrl, stage)
    loop.input_step = demo.step
    loop.pick = demo.toy
    try:
        if sim.CHECK:
            while not demo.complete:
                loop.update()
            demo.report(stage, out)
        else:
            from sim_ros2.ik_view import show
            return show(demo, context, timeline, loop, out)
    finally:
        demo.toy.events = None
        loop.input_step = loop.pick = loop.ctrl = None

