"""Run the existing Isaac controllers through an isolated Humble transport."""
import copy
import json
import os
from pathlib import Path
import sys
import traceback

import g6_live as sim
import numpy as np
import rclpy

from sim_ros2.transport import Bus, PERIOD, SIDES

OUTPUT = Path(os.environ['CGXI_ROS_OUTPUT'])
SMOL = Path(__file__).resolve().parents[1] / 'act_experiment/sticker_smol'
Base = sim.Controller


class ROSController(Base):
    active = None
    sides = ("right",) if sim.ACTION in ("pico-live", "pico-check") else SIDES

    def __init__(self, guard=None):
        if self.active is not None:
            if self.active.blocked is not None:
                raise sim.ClearanceError('Cannot restart blocked simulation')
            self.active.close()
        super().__init__(guard=guard)
        if (sim.CONTROL_PERIOD, sim.PHYSICS_HZ, sim.RENDER_HZ, sim.GRIP_PERCENT,
                sim.SIDES) != (PERIOD, 240, 60, 20, SIDES):
            raise RuntimeError('Unexpected control configuration')
        self.bus = Bus([lambda arm=a: self.read_arm(arm) for a in self.arms], self.sides)
        self.trace = (OUTPUT / (self.session+'.jsonl')).open('x', buffering=1)
        self.peak_ms = 0.
        ROSController.active = self
        print('ROS_SIM_READY', self.session, [a.ns for a in self.bus.arms], flush=True)

    @staticmethod
    def read_arm(arm):
        pads = [arm.links[sim.BODIES.index('AG105_'+s+'Pad')] for s in ('Left', 'Right')]
        xyz = arm.view.get_link_transforms()[0, pads, :3]
        gap = float((np.linalg.norm(xyz[0]-xyz[1])-.015)*1000)
        target = arm.view.get_dof_position_targets()[0, arm.index]
        return dict(q_deg=arm.actual().tolist(), target_deg=np.rad2deg(target).tolist(), gap_mm=gap)

    def observe(self):
        if self.blocked is not None or self.physics_steps != self.control_points*sim.STEPS_PER_POINT:
            raise sim.ClearanceError('Unexpected simulation feedback phase')
        self.refresh_feedback()
        self.guard.tracking(self.measured, self.buffered())
        state = self.bus.feedback(self.control_points)
        if not np.allclose(state[:, :6], self.actual, atol=1e-5, rtol=0):
            raise sim.ClearanceError('Stale ROS joint state')
        return state.ravel()

    def step(self, trajectory=None):
        # In a policy run the camera loop has already requested this frame.
        if self.physics_steps % sim.STEPS_PER_POINT == 0 and self.bus.pending is None:
            self.observe()
        super().step(trajectory)

    def sample_point(self, trajectory):
        # Stage the original rate-limited, swept and paired plan without touching
        # either live drive buffer. A trajectory callback sets the desired goal.
        gaps = trajectory() if trajectory is not None else None
        plan = copy.copy(self)
        plan.start, plan.end, plan.goal = self.start.copy(), self.end.copy(), self.goal.copy()
        plan.gap_segments = list(self.gap_segments)
        Base.sample_point(plan, (lambda: gaps) if trajectory is not None else None)
        previous = self.buffered()
        self.guard.tracking(self.measured, previous)
        received, event = self.bus.exchange(self.control_points, plan.buffered())
        self.guard.segment(previous, received, 'ROS received pair')
        self.guard.tracking(self.measured, received)
        event.update(physics_step=self.physics_steps, session=self.session,
                     min_clearance_mm=(self.minimum*1000).tolist())
        if hasattr(self, 'pico'):
            event['pico'] = self.pico
        self.trace.write(json.dumps(event, allow_nan=False)+'\n')
        self.peak_ms = max(self.peak_ms, event['read_ms']+event['goal_ms'])
        # Only the received messages can enter the interpolation buffers.
        self.start[:] = previous[:, :6]
        self.end[:] = received[:, :6]
        self.gap_segments = [(previous[i, 6], received[i, 6]) if seg is not None else None
                             for i, seg in enumerate(plan.gap_segments)]
        self.control_points = plan.control_points
        self.goal[:] = plan.goal
        self.phase, self.check_manual = plan.phase, plan.check_manual

    def close(self):
        print('ROS_SIM_END', self.session, 'points', self.control_points, 'received', self.bus.tick,
              'peak_ms', round(self.peak_ms, 3), 'blocked', self.blocked, flush=True)
        self.trace.close()
        self.bus.close()
        ROSController.active = None


def run_smol():
    # Same frozen model, cameras, control clock, chunk preview and scoring.
    sys.path.insert(0, str(SMOL/'recovery'))
    import evaluate_sim as experiment
    loop = experiment.loop
    def observed(driver):
        state = driver.ctrl.observe()
        pose = driver.observation()[0]
        return state, pose
    loop.observed = observed
    loop.Agent = experiment.Agent
    loop.OUT = OUTPUT
    loop.main()
    for text in loop.ARGS:
        path = OUTPUT / f'episode_{int(text):03}/score.json'
        row = json.loads(path.read_text())
        if row['blocked']:
            raise sim.ClearanceError(row['blocked'])
        if row['steps'] != 360 or row['physics_steps'] != 4320:
            raise RuntimeError('Incomplete episode')
        row.update(transport='rclpy Humble', model='recovery/mixed', trace=row['session']+'.jsonl')
        experiment.write(path, row)


def run_pico():
    from sim_ros2.pico_session import run
    from sim_ros2.pico_right import prepare
    from sim_ros2.pico_input import round_dir
    if os.getenv("PICO_IK") == "flat-pick":
        from sim_ros2.flat_pick import prepare, run
        if "CGXI_FLAT_CASE" in os.environ:
            from functools import partial
            from sim_ros2.flat_collect import Recorder
            recorder = Recorder(int(os.environ["CGXI_FLAT_CASE"]))
            prepare = partial(prepare, recorder=recorder)
            run = partial(run, recorder=recorder)
    elif os.getenv("PICO_IK") == "official":
        from sim_ros2.official.isaac import run
    elif os.getenv("PICO_IK") == "axes":
        from sim_ros2.axis_demo import run
    elif os.getenv("PICO_IK") in ("low", "inward", "free-inward", "endpoint"):
        from sim_ros2.low_compare import run
    elif os.getenv("PICO_IK") and os.getenv("PICO_IK") not in ("endpoint-input", "placo", "servo", "rmpflow"):
        from sim_ros2.ik_compare import run

    # Only the panel's explicit Reset action can start another round. Discard
    # the old stage, subscriptions, ROS endpoints and input stream together.
    global OUTPUT
    root = OUTPUT
    index = 0
    while True:
        result = sim.main(session=lambda *args: run(*args, out=OUTPUT), prepare_stage=prepare)
        if result != "reset" or sim.CHECK or not sim.app.is_running():
            return
        ROSController.active.close()
        sim.omni.timeline.get_timeline_interface().stop()
        sim.app.update()
        sim.omni.usd.get_context().close_stage()
        sim.app.update()
        index += 1
        OUTPUT = round_dir(root, index)
        OUTPUT.mkdir(mode=0o700)
        print("PICO_MANUAL_RESET", index, OUTPUT, flush=True)


def main():
    rclpy.init(args=[])
    sim.Controller = ROSController
    try:
        if sim.ACTION in ('pico-live', 'pico-check'):
            run_pico()
        elif sim.VLA:
            run_smol()
        else:
            sim.main()
    finally:
        if ROSController.active is not None:
            ROSController.active.close()
        sim.Controller = Base
        rclpy.shutdown()


if __name__ == '__main__':
    try:
        main()
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    sim.app.close()
