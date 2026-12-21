"""Causal PICO pose filter shared by Isaac Sim and right C6 teleoperation."""
import math

import numpy as np
from scipy.spatial.transform import Rotation


class PoseSmoother:
    """One update per validated XR frame, including frames between planner ticks.

    Device time in ns, positions in metres and rotations in XYZW order.
    A large translation innovation gradually increases the time constant.
    Rotation has its own time constant and always follows the short arc.
    """
    def __init__(self):
        self.reset()

    def reset(self):
        self.stamp = self.position = self.rotation = None

    def update(self, stamp, pose):
        position = np.asarray(pose[:3], dtype=float)
        rotation = Rotation.from_quat(pose[3:])
        if self.stamp is None:
            self.position = position.copy()
            self.rotation = rotation
        else:
            dt = (stamp - self.stamp) * 1e-9
            if dt <= 0:
                raise ValueError("PICO pose timestamps must increase")
            delta = position - self.position
            r2 = float(delta @ delta)
            tau = .018 + .105 * r2 / (r2 + .042**2)
            self.position += -math.expm1(-dt/tau) * delta
            turn = (rotation * self.rotation.inv()).as_rotvec()
            self.rotation = Rotation.from_rotvec(-math.expm1(-dt/.014) * turn) * self.rotation
        self.stamp = stamp
        return self.position.tolist() + self.rotation.as_quat().tolist()
