"""Real PhysX and ROS feedback, same recorded gesture, four solvers."""
import json
import numpy as np
import g6_live as sim

from sim_ros2.official.evaluation import SOLVERS, Trial, excerpt
from sim_ros2.pico_motion import Motion
from sim_ros2.pico_right import ToyFeedback, check_start, verify_links


def run(ctrl, context, timeline, loop, *, out):
    stage = context.get_stage()
    q0, offset = check_start(ctrl, stage)
    motion = Motion(ctrl.guard, ctrl.limits, q0, offset)
    targets = excerpt(motion, q0)
    ctrl.mode = 'pico'
    toy = loop.pick = ToyFeedback(ctrl)
    results = {'solvers': {}}
    gap = ctrl.sent_gaps[0]
    trial = None

    def step(dt):
        if toy.error is not None:
            raise toy.error
        ctrl.step(goals)

    def goals():
        if toy.status(ctrl)['pads']:
            raise RuntimeError('Unexpected toy contact')
        previous = ctrl.buffered()
        if trial is not None:
            q = trial.step(ctrl.actual[0], previous[0,:6], targets[len(trial.samples)])
            ctrl.pico = dict(solver=trial.name, **trial.samples[-1])
        else:
            u = min(1., (ctrl.control_points-begin+1)/40.)
            q = start + u*u*(3.-2.*u)*(q0-start)
            ctrl.pico = dict(solver='return')
        pt = np.array([[*q, gap]])
        if np.any(abs(q-previous[0,:6]) > ctrl.speed[0]*sim.CONTROL_PERIOD+1e-7):
            raise RuntimeError('Simulation drive would clip candidate')
        ctrl.guard.segment(previous, pt, 'planner step')
        ctrl.guard.tracking(ctrl.measured, pt)
        ctrl.goal[0] = q
        return (gap,)

    loop.input_step = step
    try:
        for name in SOLVERS:
            begin = ctrl.control_points
            start = ctrl.buffered()[0,:6].copy()
            ctrl.guard.segment(ctrl.buffered(), np.array([[*q0,gap]]), 'comparison reset')
            while ctrl.control_points < begin+48:
                loop.update()
            toy.verify_start(ctrl.guard.table)
            np.testing.assert_allclose(ctrl.actual[0], q0, atol=.25, rtol=0)
            trial = Trial(name, motion, out)
            try:
                while len(trial.samples) < len(targets):
                    loop.update()
                results['solvers'][name] = trial.metrics()
                print('SOLVER_SCORE', name, trial.metrics(), flush=True)
                (out/(name+'.json')).write_text(json.dumps(trial.samples, allow_nan=False))
            finally:
                trial.close()
                trial = None
        verify_links(ctrl, stage)
        if ctrl.bus.tick != ctrl.control_points or ctrl.physics_steps != ctrl.bus.tick*sim.STEPS_PER_POINT:
            raise RuntimeError('Incomplete feedback')
        results.update(points=ctrl.bus.tick, physics_steps=ctrl.physics_steps,
                       min_table_mm=float(1000*ctrl.minimum[0]), feedback='Isaac Sim PhysX')
        (out/'scores.json').write_text(json.dumps(results, indent=2, allow_nan=False))
        print('OFFICIAL_ISAAC_OK', ctrl.bus.tick, ctrl.physics_steps, flush=True)
    finally:
        toy.events = None
        loop.input_step = loop.pick = loop.ctrl = None
