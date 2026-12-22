"""Isolated C6 single-axis demonstration, with synthetic world-frame targets."""
import json
import numpy as np
from scipy.spatial.transform import Rotation

import g6_live as sim
from sim_ros2.pico_motion import Motion
from sim_ros2.pico_right import ToyFeedback, check_start, metal_tips, verify_links

AXES = "XYZ"
DIRECTIONS = (("Right", "Left"), ("Forward", "Back"), ("Up", "Down"))
CENTER = np.array([.1, -.4, 1.])
DOWN = Rotation.from_matrix(np.diag([1., -1., -1.]))


def stroke(axis):
    # 20 Hz, zero velocity at each turn, pause before changing axes.
    for _ in range(12):
        yield "Center", 0.
    for label, a, b, count in zip((*DIRECTIONS[axis], "Center"),
                                  (0., 100., -100.), (100., -100., 0.), (28, 56, 28)):
        for i in range(1, count+1):
            u = i/count
            yield label, a+(b-a)*u*u*(3.-2.*u)
        for _ in range(12):
            yield label, b


class Axes:
    def __init__(self, ctrl, stage):
        self.ctrl = ctrl
        ctrl.mode = "pico"
        initial, offset = check_start(ctrl, stage)
        motion = Motion(ctrl.guard, ctrl.limits, initial, offset)
        self.toy = ToyFeedback(ctrl)
        self.pads = [ctrl.arms[0].links[k] for k in (9, 11)]
        self.tips = metal_tips(stage)[:, :3]
        self.paths = []
        self.gap = float(ctrl.sent_gaps[0])
        # Check every joint segment before the first physics command.
        for axis in range(3):
            prev = ctrl.buffered()
            path = []
            for label, distance in stroke(axis):
                xyz = np.eye(3)[axis] * distance
                pt = prev.copy()
                pt[0,:6] = motion.solve(0, prev[0,:6], CENTER + xyz/1000, DOWN)
                if np.any(abs(pt[0,:6]-prev[0,:6]) > ctrl.speed[0]*sim.CONTROL_PERIOD):
                    raise ValueError("Axis trajectory exceeds a joint rate")
                ctrl.guard.segment(prev, pt, "Single axis " + AXES[axis])
                path.append((axis, label, xyz, pt))
                prev = pt
            np.testing.assert_allclose(prev[0,:6], initial, atol=.001, rtol=0)
            self.paths.append(path)
        self.number = 0
        self.play(range(3))

    def play(self, axes):
        self.number += 1
        self.axes = list(axes)
        self.path = [target for i in self.axes for target in self.paths[i]]
        self.i = 0
        self.samples = {AXES[i]: [] for i in self.axes}

    @property
    def done(self):
        return self.i == len(self.path)

    def position(self):
        # Use the PhysX transforms of both metal fingertips, not the setpoint.
        pair = self.ctrl.arms[0].view.get_link_transforms()[0, self.pads]
        tips = pair[:, :3] + Rotation.from_quat(pair[:, 3:]).apply(self.tips)
        return (tips.mean(axis=0)-CENTER)*1000

    def step(self, dt):
        if self.toy.error:
            raise self.toy.error
        if self.done:
            raise RuntimeError("Unexpected extra axis step")
        self.ctrl.step(self.goals)

    def goals(self):
        c = self.ctrl
        axis, label, xyz, pt = self.path[self.i]
        tip = self.position()
        if not np.isfinite(tip).all() or self.toy.status(c)["pads"]:
            raise RuntimeError("Invalid feedback or unexpected contact")
        if self.i == 10:
            self.toy.verify_start(c.guard.table)
        if self.i and axis != self.path[self.i-1][0]:
            np.testing.assert_allclose(tip, 0., atol=1., rtol=0)
        self.samples[AXES[axis]].append(tip)
        c.guard.tracking(c.measured, pt)
        c.guard.segment(c.buffered(), pt, "Axis feedback step")
        c.goal[0] = pt[0,:6]
        c.pico = dict(axis=AXES[axis], direction=label, target_mm=xyz.tolist(),
                      tip_mm=tip.tolist(), run=self.number)
        self.i += 1
        return (self.gap,)

    def report(self, stage, out):
        c = self.ctrl
        verify_links(c, stage)
        if c.control_points != c.bus.tick or c.physics_steps != c.control_points*sim.STEPS_PER_POINT:
            raise RuntimeError("Incomplete ROS exchange")
        result = dict(points=len(self.path), physics_steps=len(self.path)*sim.STEPS_PER_POINT,
                      min_table_mm=float(c.minimum[0]*1000), axes={})
        for i in self.axes:
            points = np.array(self.samples[AXES[i]])
            low, high = points[:,i].min(), points[:,i].max()
            cross = np.max(abs(np.delete(points, i, axis=1)))
            np.testing.assert_allclose([low, high, cross], [-100, 100, 0], atol=1., rtol=0)
            np.testing.assert_allclose(points[-1], 0., atol=1., rtol=0)
            result["axes"][AXES[i]] = dict(low_mm=float(low), high_mm=float(high),
                max_other_axis_mm=float(cross), end_mm=points[-1].tolist())
        (out/f"axes-{self.number:03d}.json").write_text(json.dumps(result, indent=2))
        print("AXES_OK", json.dumps(result), flush=True)


def run(ctrl, context, timeline, loop, *, out):
    stage = context.get_stage()
    demo = Axes(ctrl, stage)
    loop.input_step = demo.step
    loop.pick = demo.toy
    try:
        if sim.CHECK:
            while not demo.done:
                loop.update()
            demo.report(stage, out)
        else:
            from sim_ros2.axis_view import show
            show(demo, context, timeline, loop, out)
    finally:
        demo.toy.events = None
        loop.input_step = loop.pick = loop.ctrl = None

