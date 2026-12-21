"""Geometry checks for the CGXi workcell. SI lengths, joint inputs in degrees.

The USD stage defines the running simulation. A field-calibrated single arm
must instead use its own base and DH parameters (see calibration/clearance.py).
No robot SDK, IO, or safety-rated stop functions here.
"""
import math

import numpy as np
from scipy.spatial.transform import Rotation

TABLE_MARGIN = .010
PAIR_MARGIN = .020
FEEDBACK_RESERVE = .001  # extra fixed metre allowance for discrete feedback
SWEEP_MAX_DEPTH = 12
SWEEP_MIN_PAD = 1e-6
BODIES = ("G6_base", *(f"G6_link{i}" for i in range(1, 7)), "LB80_ToolSide",
          "AG105_LeftSwing", "AG105_LeftPad", "AG105_RightSwing", "AG105_RightPad")
PARENTS = (-1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 7, 10)
JOINTS = (None, *(f"G6_joint{i}" for i in range(1, 7)), "LB80_ForceTorqueJoint",
          "AG105_LeftDrive", "AG105_LeftParallel", "AG105_RightDrive", "AG105_RightParallel")
JAW_RADIUS = math.hypot(.064, .058191)
OPEN_ANGLE = math.atan2(.064, .058191)


class ClearanceError(RuntimeError):
    """Reject the entire synchronized command."""


def jaw_angle(gap):
    return OPEN_ANGLE - np.arcsin((gap / 2 - .0085) / JAW_RADIUS)


def motor_gap(angles):
    """Recover a retained symmetric drive target, even when no new gap is sent."""
    a, b = angles
    if not (math.isfinite(a) and math.isfinite(b) and abs(a-b) < 1e-6
            and -1e-6 <= a <= jaw_angle(.00005)+1e-6):
        raise ClearanceError("Invalid or asymmetric retained jaw targets")
    return float(np.clip(2 * (.0085 + JAW_RADIUS * math.sin(OPEN_ANGLE-a)), .00005, .145))


def policy_point(action, limits):
    """The shared VLA/ACT representation is degrees and mm, left then right."""
    raw = np.asarray(action, dtype=float)
    if raw.shape != (14,) or not np.isfinite(raw).all():
        raise ClearanceError("Expected 14 finite policy outputs")
    point = raw.reshape(2, 7).copy()
    point[:, :6] = np.clip(point[:, :6], limits[..., 0], limits[..., 1])
    point[:, 6] = np.clip(point[:, 6], .05, 145.) / 1000.
    return point


def next_point(previous, goal, step_limit):
    point = goal.copy()
    point[:, :6] = previous[:, :6] + np.clip(
        goal[:, :6] - previous[:, :6], -step_limit, step_limit)
    return point


def _frame(prim, index):
    q = prim.GetAttribute("physics:localRot" + index).Get()
    m = np.eye(4)
    m[:3, :3] = Rotation.from_quat([*q.GetImaginary(), q.GetReal()]).as_matrix()
    m[:3, 3] = prim.GetAttribute("physics:localPos" + index).Get()
    return m


def _bounds(box):
    aligned = box.ComputeAlignedRange()
    lo, hi = np.array(aligned.GetMin()), np.array(aligned.GetMax())
    if not (np.isfinite([lo, hi]).all() and (lo < hi).all()):
        raise ClearanceError("Missing or invalid geometry")
    return (lo + hi) / 2, (hi - lo) / 2


def _combined_bounds(cache, prims, body):
    """Union child bounds in the common body frame, including colliders."""
    boxes = [_bounds(cache.ComputeRelativeBound(p, body)) for p in prims]
    if not boxes:
        raise ClearanceError("Missing body geometry")
    centres, halves = np.moveaxis(np.asarray(boxes), 1, 0)
    low, high = (centres-halves).min(0), (centres+halves).max(0)
    return (high+low)/2, (high-low)/2


# Additional support planes at the rounded ends of link 3. Both signs are
# required because the geometry is asymmetric about the link origin.
DIAGONALS = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1)
                      for z in (-1, 1)]) / math.sqrt(3.)


def _elbow_support(body):
    from pxr import Usd, UsdGeom, UsdPhysics

    cache = UsdGeom.XformCache()
    points = []
    for prim in Usd.PrimRange(body):
        if not prim.IsA(UsdGeom.Boundable):
            continue
        if (not prim.IsA(UsdGeom.Mesh) or
                (prim.HasAPI(UsdPhysics.CollisionAPI) and
                 prim.GetAttribute("physics:approximation").Get() != "convexHull")):
            raise ClearanceError("Unexpected elbow geometry")
        matrix, reset = cache.ComputeRelativeTransform(prim, body)
        tf = np.asarray(matrix).T
        vertices = np.asarray(UsdGeom.Mesh(prim).GetPointsAttr().Get())
        if reset or not len(vertices) or not np.isfinite(vertices).all():
            raise ClearanceError("Invalid elbow mesh")
        points.append(vertices @ tf[:3, :3].T + tf[:3, 3])
    # Every triangle and the entire PhysX convex hull are inside these planes.
    return (np.vstack(points) @ DIAGONALS.T).max(axis=0) + 1e-6


def _validate_frames(frames):
    r = frames[..., :3, :3]
    if not (np.isfinite(frames).all() and np.allclose(frames[..., 3, :], [0, 0, 0, 1])
            and np.allclose(np.swapaxes(r, -2, -1) @ r, np.eye(3), atol=1e-6)
            and np.allclose(np.linalg.det(r), 1.)):
        raise ClearanceError("Invalid workcell transform")


class Workcell:
    def __init__(self, stage, *, right_frames=None, sides=None):
        """right_frames supplies base + six fixed transforms before the revolute
        rotations, plus the tool roll. Only used for single-arm offline checks.
        """
        from pxr import Sdf, Usd, UsdGeom, UsdPhysics

        if UsdGeom.GetStageMetersPerUnit(stage) != 1 or UsdGeom.GetStageUpAxis(stage) != "Z":
            raise ClearanceError("Expected a Z-up stage in metres")
        cache = UsdGeom.BBoxCache(0, ["default", "render", "proxy", "guide"])
        table = stage.GetPrimAtPath("/World/ProfileFrame/Worktop/Collision")
        if not table or not table.HasAPI(UsdPhysics.CollisionAPI):
            raise ClearanceError("Worktop collider missing")
        centre, half = _bounds(cache.ComputeWorldBound(table))
        # A plane extended past all four edges is intentionally conservative.
        self.table = max(.800, centre[2] + half[2])
        if sides is None:
            sides = ("Left", "Right") if right_frames is None else ("Right",)
        if sides not in (("Left", "Right"), ("Right",)) or (right_frames is not None and sides != ("Right",)):
            raise ClearanceError("Invalid workcell sides")
        self.sides = sides
        # In a fitted session the arbitrary start rotations make BBoxCache
        # enclose world-aligned boxes a second time in link coordinates.
        # Only link poses and joint frames change. Read the original local CAD
        # and collider bounds before posing, and use the live joint chain below.
        geometry = stage
        if sides == ("Right",) and right_frames is None:
            geometry = Usd.Stage.Open(stage.GetRootLayer(), Sdf.Layer.CreateAnonymous())
            if stage.GetPrimAtPath("/World/LeftArm").IsActive():
                raise ClearanceError("Single-arm clearance requires inactive left arm")
        local_cache = UsdGeom.BBoxCache(0, ["default", "render", "proxy", "guide"])
        self.shape = (len(self.sides), 7)
        self.pre = np.empty((len(self.sides), len(BODIES), 4, 4))
        self.post = np.broadcast_to(np.eye(4), self.pre.shape).copy()
        self.elbow_support = []
        bounds = []
        for i, side in enumerate(self.sides):
            root = f"/World/{side}Arm/"
            parts, owners, labels = [], [], []
            for j, name in enumerate(BODIES):
                body = stage.GetPrimAtPath(root + name)
                if not body or not body.HasAPI(UsdPhysics.RigidBodyAPI):
                    raise ClearanceError(f"Missing body {side}/{name}")
                if j == 0:
                    self.pre[i, j] = np.array(UsdGeom.XformCache().GetLocalToWorldTransform(body)).T
                else:
                    joint = stage.GetPrimAtPath(root + "joints/" + JOINTS[j])
                    for k, link in enumerate((BODIES[PARENTS[j]], name)):
                        targets = joint.GetRelationship(f"physics:body{k}").GetTargets()
                        if list(map(str, targets)) != [root + link]:
                            raise ClearanceError(f"Unexpected joint chain {joint}")
                    if j == 7:
                        if not joint.IsA(UsdPhysics.FixedJoint):
                            raise ClearanceError("Unexpected tool adapter joint")
                    elif not joint.IsA(UsdPhysics.RevoluteJoint) or joint.GetAttribute("physics:axis").Get() != "Z":
                        raise ClearanceError(f"Unexpected joint axis {joint}")
                    self.pre[i, j] = _frame(joint, "0")
                    self.post[i, j] = np.linalg.inv(_frame(joint, "1"))
                # Subdivide the camera, sensor, tool flange and gripper housing.
                # Each box includes both visual CAD and collision geometry.
                shape = geometry.GetPrimAtPath(root + name)
                if name == "G6_link3":
                    self.elbow_support.append(_elbow_support(shape))
                if name in ("G6_link6", "LB80_ToolSide"):
                    for child in shape.GetChildren():
                        if child.GetName() == "WristCameraMount" and child.GetChild("ArmBase"):
                            # The cable extends back up the wrist, far from
                            # the outside corners of the bracket and camera.
                            groups = {}
                            for p in child.GetChildren():
                                key = p.GetName()
                                if key == "Head":  # optical transform only
                                    continue
                                if key.startswith("Screw") or key == "RearClamp":
                                    key = "RearClamp"
                                if key == "FrontGlass":
                                    key = "D455"
                                groups.setdefault(key, []).append(p)
                            for key, prims in groups.items():
                                parts.append(_combined_bounds(local_cache, prims, shape))
                                labels.append(name + "/WristCameraMount/" + key)
                                owners.append(j)
                            continue
                        if child.IsA(UsdGeom.Xformable):
                            parts.append(_bounds(local_cache.ComputeLocalBound(child)))
                            labels.append(name + "/" + child.GetName())
                            owners.append(j)
                    if j not in owners:
                        raise ClearanceError(f"No shapes on {name}")
                elif name.startswith("AG105_") and shape.GetChild("R43"):
                    # The carrier projects sideways at the pin. Combining it
                    # with the tip would extend its full width to the table.
                    original = [p for p in shape.GetChildren() if p.IsA(UsdGeom.Xformable)
                                and p.GetName() != "R43"]
                    parts.append(_combined_bounds(local_cache, original, shape))
                    parts.append(_bounds(local_cache.ComputeLocalBound(shape.GetChild("R43"))))
                    labels.extend((name, name + "/R43"))
                    owners.extend((j, j))
                else:
                    parts.append(_bounds(local_cache.ComputeUntransformedBound(shape)))
                    labels.append(name)
                    owners.append(j)
            if i and (labels != self.labels or owners != self.owners):
                raise ClearanceError("Mismatched dual-arm geometry")
            self.labels, self.owners = labels, owners
            bounds.append(parts)
        if right_frames is not None:
            base_and_arm, roll = right_frames
            self.pre[0, :7] = base_and_arm
            self.post[0, 1:7] = np.eye(4)
            self.post[0, 7] = self.post[0, 7] @ roll
        _validate_frames(self.pre)
        _validate_frames(self.post)
        self.centres, self.half = np.moveaxis(np.asarray(bounds), 2, 0)
        self.elbow_support = np.stack(self.elbow_support)
        self.radii = self._radii()
        self.last_distances = None
        # Only compare non-neighbouring links on the same arm. The two jaws
        # branch from the adapter and must be allowed to close together.
        self.self_i, self.self_j = np.array([
            (i, j) for i, parent in enumerate(owners) for j, child in enumerate(owners)
            if parent <= 6 and child - (2 if child >= 10 else 0) >= parent + 3
        ]).T

    def _radii(self):
        # A corner is no farther from an ancestor axis than the sum of all
        # intervening translations plus its local radius, at any joint angles.
        radii = np.zeros((*self.centres.shape[:2], len(BODIES)))
        reach = np.linalg.norm(abs(self.centres) + self.half, axis=-1)
        for k, owner in enumerate(self.owners):
            j = owner
            while j > 0:
                reach[:, k] += np.linalg.norm(self.post[:, j, :3, 3], axis=1)
                radii[:, k, j] = reach[:, k]
                reach[:, k] += np.linalg.norm(self.pre[:, j, :3, 3], axis=1)
                j = PARENTS[j]
        return radii

    def angles(self, point):
        if point.shape != self.shape:
            raise ClearanceError("Invalid arm angles or jaw opening (expected degrees and metres)")
        return self._angles(point)

    def _angles(self, point):
        if (point.ndim != 2 or point.shape[1] != 7 or not np.isfinite(point).all()
                or (abs(point[:, :6]) > 720).any()
                or (point[:, 6] < .00005-1e-9).any() or (point[:, 6] > .145+1e-9).any()):
            raise ClearanceError("Invalid arm angles or jaw opening (expected degrees and metres)")
        a = np.zeros((len(point), len(BODIES)))
        a[:, 1:7] = np.deg2rad(point[:, :6])
        a[:, 8:] = jaw_angle(point[:, 6, None]) * [1, -1, 1, -1]
        return a

    def forward(self, angles):
        r = np.broadcast_to(np.eye(4), (*angles.shape, 4, 4)).copy()
        r[:, :, 0, 0] = r[:, :, 1, 1] = np.cos(angles)
        r[:, :, 1, 0] = np.sin(angles)
        r[:, :, 0, 1] = -r[:, :, 1, 0]
        frames = self.pre @ r @ self.post
        for j in range(1, len(BODIES)):
            frames[:, j] = frames[:, PARENTS[j]] @ frames[:, j]
        return frames

    def boxes(self, frames):
        parts = frames[:, self.owners]
        r = parts[..., :3, :3]
        centre = parts[..., :3, 3] + (r @ self.centres[..., None])[..., 0]
        half = (np.abs(r) @ self.half[..., None])[..., 0]
        return centre, half

    def distances(self, centre, half):
        # Signed plane clearance and Euclidean lower bound between all pairs
        # of world AABBs. Overlapping boxes have zero separation.
        if not np.isfinite([centre, half]).all():
            raise ClearanceError("Non-finite box geometry")
        table = centre[..., 2] - half[..., 2] - self.table
        if len(self.sides) == 1:
            return table, None
        delta = abs(centre[0, :, None] - centre[1]) - half[0, :, None] - half[1]
        d = np.maximum(delta, 0)
        return table, np.sqrt(np.einsum("ijk,ijk->ij", d, d))

    def _require(self, table, pair, where):
        if table.min() <= TABLE_MARGIN:
            i, k = np.unravel_index(table.argmin(), table.shape)
            raise ClearanceError(f"{where}: {self.sides[i]}/{self.labels[k]} vs table "
                                 f"{table[i,k]*1000:.2f} mm <= {TABLE_MARGIN*1000:g} mm")
        if pair is not None and pair.min() <= PAIR_MARGIN:
            i, j = np.unravel_index(pair.argmin(), pair.shape)
            raise ClearanceError(f"{where}: Left/{self.labels[i]} vs Right/{self.labels[j]} "
                                 f"{pair[i,j]*1000:.2f} mm <= {PAIR_MARGIN*1000:g} mm")

    def _self_gaps(self, frames, centre, half):
        # Broad phase followed by the 15 oriented-box separating axes. Axis
        # projection gaps are conservative lower bounds on 3-D separation.
        i, j = self.self_i, self.self_j
        delta = abs(centre[:, i] - centre[:, j]) - half[:, i] - half[:, j]
        arm, k = np.nonzero(delta.max(axis=2) <= PAIR_MARGIN)
        if not len(k):
            return arm, k, k, np.empty(0)
        i, j = i[k], j[k]
        # A single calibrated arm may have multiple independent poses in a batch.
        sizes = np.broadcast_to(self.half, half.shape)
        owner = np.asarray(self.owners)
        a = frames[arm, owner[i], :3, :3]
        b = frames[arm, owner[j], :3, :3]
        u, v = a.transpose(0,2,1), b.transpose(0,2,1)
        cross = np.cross(u[:, :, None], v[:, None]).reshape(-1, 9, 3)
        axes = np.concatenate((u, v, cross), axis=1)
        axes /= np.maximum(np.linalg.norm(axes, axis=2, keepdims=True), 1e-10)
        d = abs(axes @ (centre[arm, i] - centre[arm, j])[..., None])
        d -= abs(axes @ a) @ sizes[arm, i, :, None]
        d -= abs(axes @ b) @ sizes[arm, j, :, None]
        gap = d.max(axis=1)[:, 0]
        # The wrist cable passes the rounded elbow near a corner of the
        # oriented box. Also test the enclosing diagonal planes of link 3.
        near = np.flatnonzero(owner[i] == 3)
        if len(near):
            h, other = arm[near], j[near]
            normals = DIAGONALS @ a[near].transpose(0, 2, 1)
            offset = centre[h, other] - frames[h, 3, :3, 3]
            support = abs(normals @ b[near]) @ sizes[h, other, :, None]
            elbow = np.broadcast_to(self.elbow_support, (len(frames), len(DIAGONALS)))
            separation = (normals @ offset[..., None] - support)[..., 0] - elbow[h]
            gap[near] = np.maximum(gap[near], separation.max(axis=1))
        return arm, i, j, gap

    def check_self(self, frames, centre, half, pad, where):
        arm, i, j, gap = self._self_gaps(frames, centre, half)
        if not len(gap):
            return
        if pad is not None:
            gap -= pad[arm, i, 0] + pad[arm, j, 0]
        n = gap.argmin()
        if gap[n] <= PAIR_MARGIN:
            raise ClearanceError(f"{where}: {self.sides[arm[n]]} self clearance "
                                 f"{self.labels[i[n]]} vs {self.labels[j[n]]} "
                                 f"{gap[n]*1000:.2f} mm <= {PAIR_MARGIN*1000:g} mm")

    def feedback(self, poses, lookahead_steps=4):
        """PhysX link positions and XYZW quaternions, including actual finger deflections."""
        if poses.shape != (*self.pre.shape[:2], 7) or not np.isfinite(poses).all():
            raise ClearanceError("Missing or non-finite link feedback")
        quat = poses[..., 3:].reshape(-1, 4)
        if np.max(abs(np.sum(quat*quat, axis=1) - 1.)) > 1e-3:
            raise ClearanceError("Invalid link orientation")
        frames = self.pre.copy()
        frames[..., :3, :3] = Rotation.from_quat(quat).as_matrix().reshape(*poses.shape[:2], 3, 3)
        frames[..., :3, 3] = poses[..., :3]
        if np.max(abs(frames[:, 0, :3] - self.pre[:, 0, :3])) > 1e-4:
            raise ClearanceError("Base moved relative to the checked workcell")
        centre, half = self.boxes(frames)
        table, pair = self.distances(centre, half)
        self._require(table, pair, "feedback")
        self.check_self(frames, centre, half, None, "feedback")
        # Allow one render frame at the observed closing rate, per part/pair.
        # This is an early trip heuristic, not a bound on future acceleration.
        prior_table, prior_pair = self.last_distances or (table, pair)
        def forecast(now, last):
            if now is None:
                return None
            return now - FEEDBACK_RESERVE - lookahead_steps * np.maximum(last-now, 0.)
        self._require(forecast(table, prior_table), forecast(pair, prior_pair), "feedback forecast")
        self.last_distances = table, pair
        return table.min(), pair.min() if pair is not None else None

    def segment(self, start, end, where="waypoint"):
        """Certify the full linear joint/gap interpolation or reject both arms."""
        a, b = self.angles(start), self.angles(end)
        self._sweep(start, end, a, b, where, 0)

    def single_arm_segments(self, starts, ends, where="waypoint"):
        """Batch the same sweep across independent intervals of one fixed arm.

        A padded broad phase contains all unpadded candidates. Reuse their
        unpadded SAT gaps for the midpoint test before splitting. On a failed
        proof use the scalar traversal to report the original first failure.
        """
        if self.shape != (1, 7) or starts.shape != ends.shape or not len(starts):
            raise ClearanceError("Expected matching single-arm intervals")
        a, b = self._angles(starts), self._angles(ends)
        if not self._batch_sweep(starts, ends, a, b, 0):
            for start, end in zip(starts, ends):
                self.segment(start[None], end[None], where)

    def _batch_sweep(self, starts, ends, a, b, depth):
        # Bound the temporary pair/axis arrays even near the subdivision limit.
        if len(starts) > 128:
            cut = len(starts) // 2
            return (self._batch_sweep(starts[:cut], ends[:cut], a[:cut], b[:cut], depth)
                    and self._batch_sweep(starts[cut:], ends[cut:], a[cut:], b[cut:], depth))
        mid = (starts + ends) / 2
        m = self._angles(mid)
        frames = self.forward(m)
        centre, half = self.boxes(frames)
        pad = self.radii @ np.maximum(abs(a-m), abs(b-m))[..., None]
        padded = half + pad
        table, _ = self.distances(centre, padded)
        split = table.min(axis=1) <= TABLE_MARGIN
        row, i, j, gap = self._self_gaps(frames, centre, padded)
        if len(gap):
            if not np.isfinite(gap).all() or gap.min() <= PAIR_MARGIN:
                return False
            split[row[gap - (pad[row, i, 0] + pad[row, j, 0]) <= PAIR_MARGIN]] = True
        if not split.any():
            return True
        if (depth >= SWEEP_MAX_DEPTH or (pad[split].max(axis=(1, 2)) < SWEEP_MIN_PAD).any()
                or (centre[split, :, 2] - half[split, :, 2] - self.table <= TABLE_MARGIN).any()):
            return False
        def halves(left, right):
            return np.concatenate((left[split], right[split]))
        return self._batch_sweep(halves(starts, mid), halves(mid, ends),
                                 halves(a, m), halves(m, b), depth + 1)

    def tracking(self, measured_rad, command):
        # Actual DOFs include both passive finger joints. The pads need not
        # be exactly parallel or symmetric when they are holding something.
        if measured_rad.shape != (len(self.sides), 10) or not np.isfinite(measured_rad).all():
            raise ClearanceError("Invalid measured joints")
        a = np.zeros(self.pre.shape[:2])
        a[:, 1:7], a[:, 8:] = measured_rad[:, :6], measured_rad[:, 6:]
        self._sweep(None, None, a, self.angles(command), "tracking", 0)

    def _sweep(self, start, end, a, b, where, depth):
        if start is None:  # Feedback to the next drive target, in motor angles
            mid, m = None, (a + b) / 2
        else:
            mid = (start + end) / 2
            m = self.angles(mid)
        frames = self.forward(m)
        centre, half = self.boxes(frames)
        # Jaw angle is monotone but nonlinear in gap. The farthest angular
        # deviation from the midpoint is attained at one of the endpoints.
        excursion = np.maximum(abs(a-m), abs(b-m))
        pad = (self.radii @ excursion[..., None])
        try:
            self._require(*self.distances(centre, half + pad), where)
            self.check_self(frames, centre, half + pad, pad, where)
        except ClearanceError:
            self._require(*self.distances(centre, half), where)
            self.check_self(frames, centre, half, None, where)
            # Reject unresolved intervals rather than skip between samples.
            if depth >= SWEEP_MAX_DEPTH or pad.max() < SWEEP_MIN_PAD:
                raise
            self._sweep(start, mid, a, m, where, depth+1)
            self._sweep(mid, end, m, b, where, depth+1)
