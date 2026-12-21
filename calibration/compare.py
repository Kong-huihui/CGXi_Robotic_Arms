"""Replay Teach snapshots in the right-arm USD. Internal distances are in mm."""
import json
import os
import sys
from math import asin, atan2, degrees, hypot
from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics
from scipy.spatial.transform import Rotation


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from r43.links import pose_snapshot

SCENE = ROOT.parent / "CGXi_Dual_G6_IsaacSim.usd"
OUT = ROOT / "results"
ARM = "/World/RightArm"
# Front left (-600, -540, 800), +X right, +Y towards the mounting plates.
TARGETS = {"P1": [600., -540., 800.], "P2": [0., -540., 800.],
           "P3": [600., -540.+214., 800.], "P4": [600.-374., -540.+175., 800.]}


def transform(r=None, t=None):
    m = np.eye(4)
    if r is not None:
        m[:3, :3] = r
    if t is not None:
        m[:3, 3] = t
    return m


def rotate(axis, deg):
    return transform(Rotation.from_euler(axis, deg, degrees=True).as_matrix())


def world(stage, path):
    m = np.array(UsdGeom.XformCache().GetLocalToWorldTransform(stage.GetPrimAtPath(path))).T.copy()
    m[:3, 3] *= 1000
    return m


def usd_joint(stage, name, angle=0.):
    joint = stage.GetPrimAtPath(ARM + "/joints/" + name)

    def frame(k):
        q = joint.GetAttribute("physics:localRot" + k).Get()
        p = joint.GetAttribute("physics:localPos" + k).Get()
        r = Rotation.from_quat([*q.GetImaginary(), q.GetReal()]).as_matrix()
        return transform(r, np.array(p) * 1000)

    if angle and joint.GetAttribute("physics:axis").Get() != "Z":
        raise ValueError(name)
    return frame("0") @ rotate("z", angle) @ np.linalg.inv(frame("1"))


def arm_poses(stage, data, corrected):
    links = {"G6_base": np.eye(4)}
    m = np.eye(4)
    for i, (q, row) in enumerate(zip(data["q_deg"], np.reshape(data["dh"], (5, 6)).T), 1):
        if corrected:
            # Controller's modified DH convention, checked against SDK FK per point.
            alpha, a, d, theta, beta = row
            local = rotate("y", beta) @ rotate("x", alpha) @ transform(t=[a, 0, d]) @ rotate("z", q+theta)
        else:
            local = usd_joint(stage, f"G6_joint{i}", q)
        m = m @ local
        links[f"G6_link{i}"] = m
    if corrected:
        expected = transform(np.array(data["flange_axes_xyz"]).T, data["flange_mm_deg"][:3])
        np.testing.assert_allclose(m, expected, rtol=0, atol=1e-5)
    return links


def add_tool(stage, links, data, *, gripper_roll_deg=0.):
    tool = stage.GetPrimAtPath(ARM + "/LB80_ToolSide/AG105_145")

    def param(key):
        return tool.GetAttribute("ag105:" + key).Get()

    first, last = data["gripper"]
    if not first or not last or first["0x0202"] != last["0x0202"]:
        raise ValueError("Missing or changing gripper reading")
    pos = first["0x0202"]
    if not 0 <= pos <= 1000:
        raise ValueError(pos)
    a, b, c = (param(k) for k in ("positionQuadratic", "positionLinear", "positionOffset"))
    width = np.clip((np.sqrt(b*b+4*a*(pos-c))-b)/(2*a), param("minOpeningMm"), param("maxOpeningMm"))
    x, y = param("openLinkXmm"), param("openLinkYmm")
    lateral = width/2 - param("pivotXmm") + param("padOffsetMm")
    angle = degrees(atan2(x, y) - asin(lateral/hypot(x, y)))
    links["LB80_ToolSide"] = links["G6_link6"] @ usd_joint(stage, "LB80_ForceTorqueJoint")
    if gripper_roll_deg:
        # Rotate the adapter and AG-105 together, downstream of the wrist sensor.
        links["LB80_ToolSide"] = links["LB80_ToolSide"] @ rotate("z", gripper_roll_deg)
    ends = []
    for side in ("Left", "Right"):
        jaw = "AG105_" + side
        links[jaw+"Swing"] = links["LB80_ToolSide"] @ usd_joint(stage, jaw+"Drive", angle)
        links[jaw+"Pad"] = links[jaw+"Swing"] @ usd_joint(stage, jaw+"Parallel", -angle)
        # The metal finger extends about 0.5 mm beyond the rubber pad.
        path = ARM + "/" + jaw + "Pad"
        points = np.array(UsdGeom.Mesh(stage.GetPrimAtPath(path+"/Finger")).GetPointsAttr().Get())*1000.
        front = points[points[:, 1] > points[:, 1].max() - 0.01]
        center = (front.min(0)+front.max(0))/2
        ends.append((links[jaw+"Pad"] @ np.r_[center, 1.])[:3])
    return np.mean(ends, axis=0), float(width)


def snapshot(name, base, links, tip, reference, out=OUT):
    """Static inspection layer. Never start a controller or advance physics."""
    stage = Usd.Stage.Open(str(SCENE))
    with Usd.EditContext(stage, stage.GetSessionLayer()):
        for path in ("/World/LeftArm", ARM+"/joints", ARM+"/root_joint"):
            stage.OverridePrim(path).SetActive(False)
        def place(path, pose):
            prim = stage.GetPrimAtPath(path)
            xf = UsdGeom.Xformable(prim)
            xf.ClearXformOpOrder()
            matrix = pose.copy()
            matrix[:3, 3] /= 1000
            xf.AddTransformOp(opSuffix="teach").Set(Gf.Matrix4d(matrix.T.tolist()))

        if name.endswith("_fitted"):
            # Carry only the right plate and its horizontal bracket with the
            # effective base in this visualisation. No claim about the steelwork.
            correction = base @ np.linalg.inv(world(stage, ARM+"/G6_base") @ rotate("z", -90))
            for part in ("RobotMounts/Right", "UpperFrame/MountArmRight",
                         "UpperFrame/MountBraceUpperRight", "UpperFrame/MountBraceLowerRight"):
                path = "/World/ProfileFrame/" + part
                parent = world(stage, path.rsplit("/", 1)[0])
                place(path, np.linalg.inv(parent) @ correction @ world(stage, path))
        place(ARM, base)
        for key, pose in links.items():
            path = ARM + "/" + key
            UsdPhysics.RigidBodyAPI(stage.GetPrimAtPath(path)).GetRigidBodyEnabledAttr().Set(False)
            place(path, pose)
        pose_snapshot(stage, ARM)
        for tag, point, color in (("Tip", tip, (1., .13, .015)), ("Reference", reference, (0., .55, .97))):
            if point is None:
                continue
            marker = UsdGeom.Sphere.Define(stage, "/World/"+tag)
            marker.CreateRadiusAttr(.006)
            marker.CreateDisplayColorAttr([Gf.Vec3f(*color)])
            marker.AddTranslateOp().Set(Gf.Vec3d(*(np.asarray(point)/1000)))
        layer = stage.GetSessionLayer()
        layer.defaultPrim = "World"
        layer.customLayerData = {"cameraSettings": {"Perspective": {
            "position": Gf.Vec3d(1.42, -2.18, 1.59), "target": Gf.Vec3d(.25, -.11, 1.17)},
            "boundCamera": "/OmniverseKit_Persp"}}
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        UsdGeom.SetStageMetersPerUnit(stage, 1.)
        layer = Sdf.Layer.CreateAnonymous(".usda")
        layer.TransferContent(stage.GetSessionLayer())
        layer.subLayerPaths = [os.path.relpath(SCENE, out)]
        output = out / (name+".usda")
        if not layer.Export(str(output)):
            raise OSError(output)
    saved = Usd.Stage.Open(str(output))
    plate = world(saved, "/World/ProfileFrame/RobotMounts/Right/FaceCenter")
    np.testing.assert_allclose(plate[:3, 3], base[:3, 3], atol=1e-5)
    np.testing.assert_allclose(world(saved, ARM+"/G6_link6"), base @ links["G6_link6"], atol=1e-6)
    np.testing.assert_allclose(world(saved, "/World/Tip")[:3, 3], tip, atol=1e-6)
    for jaw in ("Left","Right"):
        body = "AG105_"+jaw+"Pad"
        np.testing.assert_allclose(world(saved, ARM+"/"+body), base @ links[body], atol=1e-6)


def rigid_transform(p, t):
    """Unconstrained least-squares fit from base points to world points, no scale."""
    x, y = p-p.mean(0), t-t.mean(0)
    u, s, vt = np.linalg.svd(x.T @ y)
    if s[1] < s[0]*1e-4 or s[0] == 0:
        raise ValueError("Need three non-collinear reference points")
    r = vt.T @ np.diag([1, 1, np.linalg.det(vt.T @ u.T)]) @ u.T
    return transform(r, t.mean(0)-r @ p.mean(0))


def fit_frame(rows):
    """Fit a proper rigid transform with no scale. Keep subsequent points independent."""
    pairs = [r for r in rows if r["id"] in ("P1", "P2", "P3") and r["target_mm"] is not None]
    if len(pairs) < 3:
        return None
    p = np.array([r["tip_base_mm"] for r in pairs])
    t = np.array([r["target_mm"] for r in pairs])
    mount = rigid_transform(p, t)
    training = [row["id"] for row in pairs]
    for row in rows:
        pred = (mount @ np.r_[row["tip_base_mm"], 1.])[:3]
        row["fitted_mm"] = pred.tolist()
        if row["target_mm"] is not None:
            row["used_for_fit"] = row["id"] in training
            delta = pred - row["target_mm"]
            row["fitted_delta_mm"] = delta.tolist()
            row["error_mm"] = float(np.linalg.norm(delta))
    return mount


def main():
    stage = Usd.Stage.Open(str(SCENE))
    base = world(stage, ARM+"/G6_base")
    rows = []
    poses = {}
    for path in sorted((ROOT/"poses").glob("P*.json"), key=lambda p: (len(p.stem),p.stem)):
        data = json.loads(path.read_text())
        ref = TARGETS.get(path.stem)
        row = {"id": path.stem, "target_mm": ref, "q_deg":data["q_deg"], "time":data["time"]}
        for key, corrected, roll in (("original", False, 0), ("candidate", True, -90)):
            mount = base @ rotate("z", roll)
            links = arm_poses(stage, data, corrected)
            local_tip, gap = add_tool(stage, links, data)
            tip = (mount @ np.r_[local_tip, 1.])[:3]
            row["gap_mm"] = gap
            row[key+"_mm"] = tip.tolist()
            if corrected:
                row["tip_base_mm"] = local_tip.tolist()
                poses[path.stem] = links
            if ref is not None:
                row[key+"_delta_mm"] = (tip-ref).tolist()
            snapshot(path.stem+"_"+key, mount, links, tip, ref)
        rows.append(row)
    mount = fit_frame(rows)
    if mount is not None:
        print("effective base to world [mm]", mount)
        (OUT/"base_to_world_mm.json").write_text(json.dumps(mount.tolist(),indent=2)+"\n")
        for row in rows:
            snapshot(row["id"]+"_fitted", mount, poses[row["id"]], row["fitted_mm"], row["target_mm"])
    for row in rows:
        print(row["id"], "target", row["target_mm"], "original", np.round(row["original_mm"], 2),
              "candidate", np.round(row["candidate_mm"], 2), "fitted", row.get("fitted_mm"),
              "error_mm", row.get("error_mm"))
    (OUT/"comparison.json").write_text(json.dumps(rows,indent=2)+"\n")
    if mount is not None:
        template = (ROOT/"report.template").read_text()
        (OUT/"report.html").write_text(template.replace("__POINTS__",json.dumps(rows,allow_nan=False)))


if __name__ == "__main__":
    main()
