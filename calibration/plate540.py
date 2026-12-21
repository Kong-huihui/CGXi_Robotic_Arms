"""Offline right-arm mount fit with the centre of the mating face 540 mm above the worktop."""
import json
from math import asin, degrees

import numpy as np
from pxr import Usd
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from compare import (ARM, OUT, ROOT, SCENE, TARGETS, add_tool, arm_poses, rigid_transform,
                     rotate, snapshot, transform, world)


DEST = OUT / "plate540"
FACE = "/World/ProfileFrame/RobotMounts/Right/FaceCenter"
HEIGHT = 540.
POINTS = ("P1", "P2", "P3", "P4")
SELECTED = "pitch"


def fit(local, target, nominal, mode):
    """All models fit horizontal translation. Eliminate it by centering for each rotation."""
    if mode == "free":
        return rigid_transform(local, target)
    axes = {"vertical": "yz", "tilt": "xyz", "pitch": "x"}[mode]

    def pose(angles):
        # World X is parallel to the front edge. Positive Rx brings the top towards the operator.
        xyz = np.zeros(3)
        for axis, angle in zip(axes, angles):
            xyz["xyz".index(axis)] = angle
        rot = Rotation.from_euler("xyz", xyz, degrees=True).as_matrix() @ nominal
        t = (target - local @ rot.T).mean(axis=0)
        t[2] = target[0, 2] + HEIGHT
        return transform(rot, t)

    def residual(angles):
        m = pose(angles)
        return (local @ m[:3, :3].T + m[:3, 3] - target).ravel()

    result = least_squares(residual, np.zeros(len(axes)), ftol=1e-12, xtol=1e-12, gtol=1e-12)
    if not result.success:
        raise RuntimeError(result.message)
    return pose(result.x)


def predict(m, points):
    return points @ m[:3, :3].T + m[:3, 3]


def tilt(m):
    return degrees(asin(-m[2, 2]))


def evaluate(local, target, nominal, mode):
    """Primary evaluation fits P1-P3 only. Each cross-validation fold refits from scratch."""
    m = fit(local[:3], target[:3], nominal, mode)
    delta = predict(m, local) - target
    folds = {}
    for i, label in enumerate(POINTS):
        keep = np.arange(len(POINTS)) != i
        other = fit(local[keep], target[keep], nominal, mode)
        d = predict(other, local[i]) - target[i]
        folds[label] = dict(error_mm=float(np.linalg.norm(d)), tilt_deg=tilt(other))
    cv = np.array([r["error_mm"] for r in folds.values()])
    return dict(base_to_world_mm=m.tolist(), incline_deg=tilt(m),
                fit_rms_mm=float(np.sqrt(np.sum(delta[:3]**2)/3)),
                p4_error_mm=float(np.linalg.norm(delta[3])), p4_delta_mm=delta[3].tolist(),
                leave_one_out=folds, cv_rms_mm=float(np.sqrt(np.mean(cv**2))))


def save(name, data):
    (DEST/name).write_text(json.dumps(data, indent=2, allow_nan=False)+"\n")


def main():
    DEST.mkdir(exist_ok=True)
    stage = Usd.Stage.Open(str(SCENE))
    face = world(stage, FACE)
    np.testing.assert_allclose(face, world(stage, ARM+"/G6_base"), atol=1e-5)
    nominal = (face @ rotate("z", -90))[:3, :3]
    targets = np.array([TARGETS[i] for i in POINTS])
    paths = sorted((ROOT/"poses").glob("P*.json"))
    links, tips = {}, {}
    for path in paths:
        sample = json.loads(path.read_text())
        if sample["arm"] != "Right":
            raise ValueError(path)
        links[path.stem] = arm_poses(stage, sample, True)
        tips[path.stem], _ = add_tool(stage, links[path.stem], sample)
    local = np.array([tips[i] for i in POINTS])
    models = {key: evaluate(local, targets, nominal, key)
              for key in ("free", "vertical", "tilt", "pitch")}
    for key, result in models.items():
        print(key, "tilt_deg", round(result["incline_deg"], 4),
              "P4_mm", round(result["p4_error_mm"], 4), "CV_mm", round(result["cv_rms_mm"], 4))
    m = np.array(models[SELECTED]["base_to_world_mm"])
    np.testing.assert_allclose(m[:3,:3].T @ m[:3,:3], np.eye(3), atol=1e-10)
    np.testing.assert_allclose(np.linalg.det(m[:3,:3]), 1., atol=1e-10)
    rows = {}
    for key, tip in tips.items():
        p = predict(m, tip)
        ref = TARGETS.get(key)
        row = dict(tip_mm=p.tolist(), target_mm=ref, used_for_fit=key in POINTS[:3])
        if ref is not None:
            row.update(delta_mm=(p-ref).tolist(), error_mm=float(np.linalg.norm(p-ref)))
        rows[key] = row
        name = key+"_fitted"
        snapshot(name, m, links[key], p, ref, out=DEST)
        saved = Usd.Stage.Open(str(DEST/(name+".usda")))
        contact = world(saved, FACE)
        np.testing.assert_allclose(contact @ rotate("z", -90), m, atol=1e-6, rtol=0)
        np.testing.assert_allclose(contact[2, 3]-targets[0, 2], HEIGHT, atol=1e-6, rtol=0)
        print(key, np.round(p, 3), "delta_mm", row.get("delta_mm"))
    save("base_to_world_mm.json", m.tolist())
    save("comparison.json", dict(height_mm=HEIGHT, origin=FACE, selected=SELECTED,
                                 models=models, poses=rows))


if __name__ == "__main__":
    main()
