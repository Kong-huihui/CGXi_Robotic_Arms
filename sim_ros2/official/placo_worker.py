"""Isolated fixed-base adaptation of XR Robotics' frame and manipulability tasks."""
import json
from pathlib import Path
import sys

import numpy as np
import placo

# Native solver output must not be confused with a valid result.
def reply(value):
    print('@' + json.dumps(value, allow_nan=False), flush=True)


model = json.loads(input())
path = Path('/tmp/arm.urdf')
path.write_text(model['kinematic_urdf'])
robot = placo.RobotWrapper(str(path))
if list(robot.model.names)[2:] != model['names']:
    raise ValueError('Placo joint order mismatch')
limits = [robot.get_joint_limits(name) for name in model['names']]
solver = placo.KinematicsSolver(robot)
solver.mask_fbase(True)
solver.dt = model['period']
solver.enable_joint_limits(True)
solver.enable_velocity_limits(True)
tip = model['tip']
frame = None
reply('ready')
for line in sys.stdin:
    req = json.loads(line)
    robot.state.q[7:] = np.radians(req['q'])
    robot.update_kinematics()
    actual = robot.get_T_world_frame(tip)
    np.testing.assert_allclose(actual, req['current'], rtol=0, atol=1e-6)
    if frame is None:
        frame = solver.add_frame_task(tip, actual)
        frame.configure('right', 'soft', 1.)
        # Same secondary task and weight as XRoboToolkit's BaseTeleopController.
        dexterity = solver.add_manipulability_task(tip, 'both', 1.)
        dexterity.configure('manipulability', 'soft', .01)
    frame.T_world_frame = np.asarray(req['goal'])
    if 'lower' in req:  # Older simulators validate both steps after solving.
        for name, bounds, lo, hi in zip(model['names'], limits, np.radians(req['lower']),
                                         np.radians(req['upper']), strict=True):
            robot.set_joint_limits(name, max(bounds[0], lo), min(bounds[1], hi))
    solver.solve(True)
    reply(dict(q=np.degrees(robot.state.q[7:]).tolist()))
