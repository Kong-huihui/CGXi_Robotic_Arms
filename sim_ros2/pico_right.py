"""Rebuild the calibrated right C6 in a transient, dynamic Isaac session layer."""
import json
import os
from pathlib import Path

import numpy as np
from pxr import Gf, Usd, UsdGeom
from scipy.spatial.transform import Rotation

from calibration.clearance import read_pose
from calibration.compare import ARM, ROOT, world
from g6_clearance import BODIES, JOINTS, ClearanceError, Workcell
from plush import LINKS
from yellow_toy import TOY

VALIDATION = ROOT/"c6_ros2/validation"
RECORD = VALIDATION/"third_readback.json"
FITTED = ROOT/"results/plate540/gripper90"
RIGHT = ("Right",)
# Static initial joint state only for the independent Cartesian axis demo.
AXIS_CENTER = np.array([54.32529775, -16.26052597, 107.16064665, 272.32282510, 36.25123838, -92.28404045])
# Flat-pick simulation only. Open metal tips at (325, -390, 865) mm,
# tool +Z straight down, on the same joint branch as the grasp.
FLAT_PARK = np.array([62.61854522, -55.14412013, 122.04369245,
                      297.18501543, 27.98913285, -93.28550037])
# Closed fingertip midpoint, in metres. From jaws down, rotate about
# fixed workcell Z, Y, X in that order for a diagonal approach to the head.
READY_TIP = np.array([.070, -.395, 1.080])
READY_ROTATION = (Rotation.from_euler("zyx", [-110., -12., -10.], degrees=True)
                  * Rotation.from_matrix(np.diag([1., -1., -1.])))


def _pick_view(height, offset):
    # Translate eye and target together so the controller basis stays fixed.
    target = np.array([*READY_TIP[:2], height])
    return (target + offset).tolist(), target.tolist()


GRIP_VIEW = _pick_view(1.002, [-.670, -.182, .148])
HIGH_VIEW = _pick_view(.965, [-.330, -.235, .575])


def toy_xy():
    # Leave the recorded near-table wrist sweep free of the plush.
    return (-.32, -.395) if os.getenv("PICO_IK") else READY_TIP[:2]


def place_toy(stage, table):
    # The four sprung contact faces are siblings of the toy in the USD.
    # Move all of them by the same displacement, preserving the joint rest pose.
    origin = stage.GetPrimAtPath(TOY).GetAttribute("xformOp:translate").Get()
    delta = Gf.Vec3d(*toy_xy(), table+.0004) - origin
    for path in (TOY, *LINKS):
        attr = stage.GetPrimAtPath(path).GetAttribute("xformOp:translate")
        attr.Set(attr.Get()+delta)


class ToyFeedback:
    """Read spring displacement for the existing plush cover. No scripted grasp."""
    def __init__(self, ctrl, check_contact=None):
        import omni.physx
        from pxr import PhysicsSchemaTools

        self.body = ctrl.physics.create_articulation_view(TOY)
        if self.body.count != 1:
            raise ClearanceError("Expected one yellow plush")
        names = self.body.get_metatype(0).dof_names
        self.indices = [names.index("Spring"+link.split("/")[-1]) for link in LINKS]
        self.seen = [-100, -100]
        self.both_start = self.both_last = self.table_tick = -100
        self.error = None
        pads = {ARM+"/AG105_"+side+"Pad": i for i, side in enumerate(("Left", "Right"))}
        parts = {TOY, *LINKS}
        paths = {}

        def path(key):
            if key not in paths:
                paths[key] = str(PhysicsSchemaTools.intToSdfPath(key))
            return paths[key]

        def contact(headers, data):
            try:
                tick = ctrl.physics_steps
                for h in headers:
                    if not h.num_contact_data:
                        continue
                    a, b = path(h.actor0), path(h.actor1)
                    if a not in parts and b not in parts:
                        continue
                    other = b if a in parts else a
                    if check_contact is not None and other.startswith(ARM+"/"):
                        collider = path(h.collider1 if a in parts else h.collider0)
                        try:
                            check_contact(other, a if a in parts else b, collider)
                        except ClearanceError as e:
                            source = path(h.collider0 if a in parts else h.collider1)
                            raise ClearanceError(f"{e} ({source})") from e
                    if other not in pads:
                        collider = path(h.collider1 if a in parts else h.collider0)
                        if collider.startswith("/World/ProfileFrame/Worktop"):
                            self.table_tick = tick
                        continue
                    start = h.contact_data_offset
                    impulse = sum((np.asarray(data[i].impulse) for i in
                                   range(start, start+h.num_contact_data)), np.zeros(3))
                    if not np.isfinite(impulse).all():
                        raise ClearanceError("Non-finite toy contact")
                    if np.linalg.norm(impulse) > .1 * ctrl.physics_dt:
                        self.seen[pads[other]] = tick
                        if min(self.seen) == tick:
                            if tick-self.both_last > 4:
                                self.both_start = tick
                            self.both_last = tick
            except Exception as exc:
                self.error = exc

        self.events = omni.physx.get_physx_simulation_interface().subscribe_contact_report_events(contact)

    def status(self, ctrl):
        tick = ctrl.physics_steps
        pose = self.body.get_root_transforms()[0]
        if not np.isfinite(pose).all() or abs(np.linalg.norm(pose[3:])-1) > .001:
            raise ClearanceError("Invalid toy pose")
        # Track the body centre rather than the feet, which rise if it tips.
        centre = pose[2] + .093 * (1 - 2*(pose[3]**2+pose[4]**2))
        rise = float(centre - ctrl.guard.table - .093)
        both = tick-self.both_last <= 4
        lifted = (both and self.both_last-self.both_start >= 24
                  and tick-self.table_tick >= 24 and rise > .010)
        pads = 2 if both else int(tick-max(self.seen) <= 4)
        return dict(pads=pads, lifted=bool(lifted), rise_mm=round(rise*1000, 1))

    def compression(self):
        return self.body.get_dof_positions()[0, self.indices]*np.array([1.,-1.,1.,-1.])

    def verify_start(self, table):
        pose = self.body.get_root_transforms()[0]
        if (not np.isfinite(pose).all() or abs(pose[6]) < .999
                or np.linalg.norm(pose[:3] - [*toy_xy(), table]) > .002):
            raise ClearanceError("Yellow plush did not settle upright on the worktop")
        print("PICO_PLUSH_READY", "base_mm", (pose[:3]*1000).round(2), flush=True)


def place(stage, path, matrix):
    prim = stage.GetPrimAtPath(path)
    # Keep the source op names and precision that PhysX writes each frame.
    if path.startswith(ARM):
        if prim.GetAttribute("xformOp:orient"):
            x, y, z, w = Rotation.from_matrix(matrix[:3, :3]).as_quat()
            prim.GetAttribute("xformOp:orient").Set(Gf.Quatd(w, x, y, z))
            prim.GetAttribute("xformOp:translate").Set(Gf.Vec3d(*matrix[:3, 3]))
        else:
            prim.GetAttribute("xformOp:transform").Set(Gf.Matrix4d(matrix.T.tolist()))
        return
    xf = UsdGeom.Xformable(prim)
    xf.ClearXformOpOrder()
    xf.AddTransformOp(opSuffix="rightC6").Set(Gf.Matrix4d(matrix.T.tolist()))


def joint_frame(joint, suffix, matrix):
    x, y, z, w = Rotation.from_matrix(matrix[:3, :3]).as_quat()
    joint.GetAttribute("physics:localRot"+suffix).Set(Gf.Quatf(float(w), float(x), float(y), float(z)))
    joint.GetAttribute("physics:localPos"+suffix).Set(Gf.Vec3f(*matrix[:3, 3].tolist()))


def metal_tips(stage):
    # Same front face centres as calibration.compare.add_tool, in metres.
    offsets = []
    for side in ("Left", "Right"):
        path = ARM + "/AG105_" + side + "Pad/Finger"
        pts = np.asarray(UsdGeom.Mesh(stage.GetPrimAtPath(path)).GetPointsAttr().Get(), dtype=float)
        front = pts[pts[:, 1] > pts[:, 1].max() - .00001]
        offsets.append((front.min(axis=0) + front.max(axis=0)) / 2)
    return np.column_stack((offsets, np.ones(2)))


def midpoint(links, offsets):
    return (links[[9, 11]] @ offsets[..., None])[:, :3, 0].mean(axis=0)


def open_start():
    from sim_ros2.low_compare import ORIGIN, GAP
    if os.getenv("CGXI_TABLE_PICK") == "1" and os.getenv("PICO_IK") == "flat-pick":
        # Vertical, fully open, metal tips at (-30, -338, 1020) mm.
        # Match the measured J6 revolution without a wrist turn.
        j6 = 266.32572742 if os.getenv("CGXI_MEASURED_PICK") == "1" else -93.67427258
        return np.array([66.41022236, 2.97061567, 99.44874989,
                         262.01791013, 24.18696720, j6]), GAP
    return (FLAT_PARK if os.getenv("PICO_IK") == "flat-pick" else ORIGIN).copy(), GAP


def arm_snapshot():
    """Copy only measured joints and opening from an offline, read-only session."""
    path = os.getenv("PICO_SIM_START")
    if not path or os.getenv("PICO_IK") not in ("rmpflow", "placo", "servo"):
        return None
    data = json.loads(Path(path).read_text())
    initial = np.array(data["initial"], dtype=float)
    if (data["mode"] != "shadow" or data["writes_enabled"] is not False
            or initial.shape != (1, 7) or not np.isfinite(initial).all()
            or not .00005 <= initial[0,6] <= .145):
        raise ClearanceError("Invalid right-arm shadow snapshot")
    return initial[0], data["source_time"]


def prepare(stage):
    from r43.links import Linkage

    record = json.loads(RECORD.read_text())
    models, initial, tip = read_pose(stage, record)
    expected = json.loads((VALIDATION/"lift_summary.json").read_text())["runs"][-1]
    if expected["time"] != record["time"] or expected["result"] != ["reached"]:
        raise ClearanceError("Right C6 initial record mismatch")
    np.testing.assert_allclose(tip, expected["tip_mm"], rtol=0, atol=1e-4)
    if os.getenv("PICO_IK") in ("axes", "official", "placo", "servo", "rmpflow"):
        initial[0, :6] = AXIS_CENTER
        tip = np.array([100., -400., 1000.])
    snapshot = arm_snapshot()
    if snapshot is not None:
        initial[0], record["time"] = snapshot
        tip = midpoint(models[0].forward(models[0].angles(initial))[0], metal_tips(stage))*1000
    if os.getenv("PICO_IK") in ("low", "inward", "free-inward", "endpoint", "endpoint-input", "flat-pick"):
        q, gap = open_start()
        initial[0] = [*q, gap]
        tip = midpoint(models[0].forward(models[0].angles(initial))[0], metal_tips(stage))*1000
    for model in models:
        model.segment(initial, initial, "C6 initial clearance")
    # +90 degrees downstream of the force sensor, matching gripper90/P6.
    model = models[0]
    angles = model.angles(initial)
    frames = model.forward(angles)[0]
    base = frames[0]
    # The static fitted layer disables physics. Copy only its bracket transforms.
    static = Usd.Stage.Open(str(FITTED/"P6_fitted.usda"))
    with Usd.EditContext(stage, stage.GetSessionLayer()):
        stage.OverridePrim("/World/LeftArm").SetActive(False)
        place_toy(stage, model.table)
        for part in ("RobotMounts/Right", "UpperFrame/MountArmRight",
                     "UpperFrame/MountBraceUpperRight", "UpperFrame/MountBraceLowerRight"):
            path = "/World/ProfileFrame/"+part
            xf = UsdGeom.Xformable(static.GetPrimAtPath(path))
            place(stage, path, np.array(xf.GetLocalTransformation()).T)
        place(stage, ARM, base)
        if os.getenv("PICO_IK") == "rmpflow" and os.getenv("PICO_SIM_COMBINED") == "1":
            joint = stage.GetPrimAtPath(ARM+"/joints/G6_joint5")
            damping = joint.GetAttribute("drive:angular:physics:damping")
            original = damping.Get()
            if not damping.Set(10.*original):
                raise RuntimeError("Cannot set simulated J5 damping")
            print("DRIVE_DAMPING", original, damping.Get(), flush=True)
        for j, body in enumerate(BODIES):
            place(stage, ARM+"/"+body, np.linalg.inv(base) @ frames[j])
            if j == 0:
                continue
            joint = stage.GetPrimAtPath(ARM+"/joints/"+JOINTS[j])
            if j <= 7:
                joint_frame(joint, "0", model.pre[0, j])
                joint_frame(joint, "1", np.linalg.inv(model.post[0, j]))
            if j != 7:
                deg = float(np.rad2deg(angles[0, j]))
                # Set both initial joint coordinates and drive targets before
                # the first physics frame, including the recorded J4 revolution.
                for name in ("state:angular:physics:position", "drive:angular:physics:targetPosition"):
                    attr = joint.GetAttribute(name)
                    if attr:
                        attr.Set(deg)
        Linkage(stage, ARM).update(angles[0, 8:])
        if stage.GetPrimAtPath("/World/LeftArm").IsActive():
            raise ClearanceError("Left arm still active")
        np.testing.assert_allclose(world(stage, "/World/ProfileFrame/RobotMounts/Right/FaceCenter")[:3, 3],
                                   base[:3, 3]*1000, rtol=0, atol=1e-4)
        dynamic = Workcell(stage, sides=RIGHT)
        dynamic.segment(initial, initial, "C6 dynamic start")
        actual = dynamic.forward(dynamic.angles(initial))[0]
        np.testing.assert_allclose(actual, frames, rtol=0, atol=1e-6)
        np.testing.assert_allclose(midpoint(actual, metal_tips(stage))*1000, tip, rtol=0, atol=.001)
        for j, body in enumerate(BODIES):
            matrix = np.asarray(UsdGeom.XformCache().GetLocalToWorldTransform(
                stage.GetPrimAtPath(ARM+"/"+body))).T
            np.testing.assert_allclose(matrix, actual[j], rtol=0, atol=1e-6)
    print("PICO_C6_FITTED", record["time"], "tip_mm", tip.round(3), "gap_mm", initial[0,6]*1000,
          "roll_deg +90", flush=True)
    if stage.GetRootLayer().realPath == str(Path(__file__).with_name("flat_d455.usda")):
        from sim_ros2 import beam_camera
        with Usd.EditContext(stage, stage.GetSessionLayer()):
            beam_camera.install(stage)
    # Freeze the local shape bounds before PhysX starts writing link poses.
    stage.SetEditTarget(stage.GetSessionLayer())
    return dynamic


def check_start(ctrl, stage):
    """Compare live PhysX links against the recorded start and its joint frames."""
    record = json.loads(RECORD.read_text())
    expected = np.array(record["q_deg"])
    gap = .00005
    if os.getenv("PICO_IK") in ("axes", "official", "placo", "servo", "rmpflow"):
        expected = AXIS_CENTER.copy()
    snapshot = arm_snapshot()
    if snapshot is not None:
        expected, gap = snapshot[0][:6], snapshot[0][6]
    if os.getenv("PICO_IK") in ("low", "inward", "free-inward", "endpoint", "endpoint-input", "flat-pick"):
        expected, gap = open_start()
    if ctrl.sides != ("right",) or len(ctrl.arms) != 1:
        raise ClearanceError("Expected only the calibrated right arm")
    arm = ctrl.arms[0]
    feedback = arm.view.get_link_transforms()[0, arm.links]
    frames = np.repeat(np.eye(4)[None], len(BODIES), axis=0)
    frames[:, :3, :3] = Rotation.from_quat(feedback[:, 3:]).as_matrix()
    frames[:, :3, 3] = feedback[:, :3]
    tips = metal_tips(stage)
    tip = midpoint(frames, tips)
    point = np.array([[*expected, gap]])
    computed = ctrl.guard.forward(ctrl.guard.angles(point))[0]
    target = midpoint(computed, tips)
    error = np.linalg.norm(tip-target)
    print("PICO_C6_PHYSX", "tip_mm", (tip*1000).round(3), "error_mm", round(error*1000, 3),
          "q_deg", ctrl.actual.round(4), "gap_mm", ctrl.sent_gaps*1000, flush=True)
    np.testing.assert_allclose(ctrl.actual[0], expected, atol=.25, rtol=0)
    np.testing.assert_allclose(ctrl.sent_gaps, [gap], atol=1e-6, rtol=0)
    np.testing.assert_allclose(frames[:, :3, 3], computed[:, :3, 3], atol=.003, rtol=0)
    np.testing.assert_allclose(frames[:, :3, :3], computed[:, :3, :3], atol=.01, rtol=0)
    if not error < .003:
        raise ClearanceError("PhysX tip disagrees with calibrated start")
    offset = np.linalg.inv(computed[7]) @ np.r_[target, 1.]
    if snapshot is not None:
        # Keep the same fixed planning TCP as the C6 even when jaws are open.
        closed = point.copy()
        closed[0, 6] = .00005
        links = ctrl.guard.forward(ctrl.guard.angles(closed))[0]
        offset = np.linalg.solve(links[7], np.r_[midpoint(links, tips), 1.])
    return expected, offset


def verify_links(ctrl, stage):
    """Catch a frozen USD overlay hiding a moving articulation."""
    arm = ctrl.arms[0]
    feedback = arm.view.get_link_transforms()[0, arm.links]
    cache = UsdGeom.XformCache()
    visible = np.stack([np.asarray(cache.GetLocalToWorldTransform(
        stage.GetPrimAtPath(ARM+"/"+body))).T for body in BODIES])
    np.testing.assert_allclose(visible[:, :3, 3], feedback[:, :3], rtol=0, atol=.001)
    np.testing.assert_allclose(visible[:, :3, :3], Rotation.from_quat(feedback[:, 3:]).as_matrix(),
                               rtol=0, atol=.003)
