"""Relative right-controller 6-DoF input for the calibrated C6 simulation."""
import numpy as np
from scipy.spatial.transform import Rotation

from g6_clearance import ClearanceError

# XRoboToolkit sends XYZ and XYZW. First convert to right, away, up.
BASIS = np.array([[1., 0., 0.], [0., 0., -1.], [0., 1., 0.]])


class JointTargetLimit(ClearanceError):
    """Only a converged, finite IK target outside a model joint's travel."""
    def __init__(self, joint, degrees):
        self.joint = joint
        super().__init__(f"PICO J{joint} target {degrees:.3f} deg outside joint limits")


def bound(v, radius):
    return v * (radius / max(radius, np.linalg.norm(v)))


def view_heading(transform):
    """Project the viewport's right axis onto the table. Gf uses row vectors."""
    x, y = transform[0][0], transform[0][1]
    length = np.hypot(x, y)
    if not np.isfinite(length) or length < 1e-6:
        raise ClearanceError("Invalid PICO viewport orientation")
    return float(np.arctan2(y, x))


def relative(reference, pose, basis=BASIS):
    shift = basis @ (np.array(pose[:3]) - reference[:3])
    change = Rotation.from_quat(pose[3:]) * Rotation.from_quat(reference[3:]).inv()
    if change.magnitude() > np.deg2rad(160.):
        raise ClearanceError("PICO rotation near 180 degrees, direction ambiguous")
    return shift, Rotation.from_matrix(basis @ change.as_matrix() @ basis.T)


def free_ik(motion, q, target):
    """Smallest joint increment for XYZ only. No rotation rows in this Jacobian."""
    q = q.copy()
    for _ in range(12):
        xyz, rot, links = motion.tool(0, q)
        if np.linalg.norm(target - xyz) < 1e-7:
            low, high = motion.limits[0].T
            if not (np.isfinite(q).all() and np.all(q >= low) and np.all(q <= high)):
                raise ValueError("Free IK outside joint limits")
            return q, rot
        joints = links[:6] @ motion.guard.pre[0, 1:7]
        jac = np.cross(joints[:, :3, 2], xyz - joints[:, :3, 3]).T
        step, _, rank, _ = np.linalg.lstsq(jac, target-xyz, rcond=None)
        if rank != 3:
            raise ValueError("Rank deficient position Jacobian")
        q += np.degrees(step)
    raise ValueError("Unconverged position IK")


class Motion:
    def __init__(self, guard, limits, initial, pivot_offset):
        self.guard = guard
        self.limits = limits
        self.pivot_offset = pivot_offset
        self.anchors = [None]
        self.pickup = [None]
        self.home = [self.tool(0, initial)[:2]]

    def tool(self, i, degrees):
        # A fixed TCP at the calibrated closed metal fingertip midpoint. Changing the gap alone
        # never moves the arm. Use this stage's joint frames, including the tool.
        angles = np.zeros(self.guard.pre.shape[:2])
        angles[i, 1:7] = np.deg2rad(degrees)
        links = self.guard.forward(angles)[i]
        pivot = (links[7] @ self.pivot_offset)[:3]
        return pivot, Rotation.from_matrix(links[7, :3, :3]), links

    def joint_delta(self, i, p, links, dp, dr):
        """Local linear estimate in degrees for a world-frame tool displacement."""
        joints = links[:6] @ self.guard.pre[i, 1:7]
        axes = joints[:, :3, 2]
        jac = np.vstack((np.cross(axes, p-joints[:, :3, 3]).T, axes.T))
        if np.linalg.cond(jac) > 500:
            raise ClearanceError("PICO singular arm pose")
        return np.rad2deg(np.linalg.solve(jac, np.concatenate((dp, dr))))

    def solve(self, i, start, position, rotation):
        q = start.copy()
        for _ in range(16):
            p, r, links = self.tool(i, q)
            dp = position - p
            dr = (rotation * r.inv()).as_rotvec()
            if np.linalg.norm(dp) < 1e-6 and np.linalg.norm(dr) < 1e-5:
                low, high = self.limits[i].T
                if not (np.isfinite(q).all() and np.isfinite(self.limits[i]).all()
                        and (low < high).all()):
                    raise ClearanceError("Invalid PICO joint data")
                outside = np.flatnonzero((q < low) | (q > high))
                if outside.size:
                    j = int(outside[0])
                    raise JointTargetLimit(j+1, q[j])
                return q
            q += bound(self.joint_delta(i, p, links, dp, dr), 12.)
        raise ClearanceError("PICO pose outside IK range")

    def grip(self, i, pose, sent, heading=0.):
        # Freeze the view until release, including when the wrist camera moves.
        if not np.isfinite(heading):
            raise ClearanceError("Invalid PICO view heading")
        basis = Rotation.from_euler("z", heading).as_matrix() @ BASIS
        self.anchors[i] = (pose, *self.tool(i, sent)[:2], basis)
        self.pickup[i] = np.array(sent, copy=True)

    def release(self, i):
        self.anchors[i] = None
        self.pickup[i] = None

    def stationary_pickup(self, i, pose):
        """Hold the grip's joints until the first pose change. Never snap back."""
        if self.pickup[i] is not None:
            ref = self.anchors[i][0]
            # Quaternion signs are interchangeable. Ignore normalization
            # roundoff only, with no spatial or angular input deadband.
            turn = Rotation.from_quat(pose[3:]) * Rotation.from_quat(ref[3:]).inv()
            if not np.array_equal(ref[:3], pose[:3]) or turn.magnitude() > 8*np.finfo(float).eps:
                self.pickup[i] = None
        return self.pickup[i]

    def plan(self, i, pose, previous, speed, dt):
        """Return both the full request and a nearby 20 Hz target for preflight."""
        ref, origin, attitude, basis = self.anchors[i]
        shift, turn = relative(ref, pose, basis)
        requested = self.solve(i, previous, origin + shift, turn * attitude)
        # Pass the 1:1 target through unless a model joint cannot reach it in dt.
        dq = requested - previous
        scale = max(1., np.max(abs(dq)/(speed*dt)))
        return requested, requested if scale == 1. else previous + dq/scale
