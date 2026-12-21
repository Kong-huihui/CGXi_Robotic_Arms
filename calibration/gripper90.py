"""Replay recorded angles with a quarter-turn of the right gripper, keeping the plate fit frozen."""
import json
from math import atan2, degrees

import numpy as np
from pxr import Usd, UsdGeom

from compare import ARM, ROOT, SCENE, TARGETS, add_tool, arm_poses, snapshot, world
from plate540 import DEST as PLATE, predict


DEST = PLATE / "gripper90"
ROLL = 90.  # The unoriented seam cannot distinguish +90 and -90 degrees.


def seam(stage):
    """Average the opposing inner rubber edges at the distal end of each pad, in world mm."""
    edges = []
    for side, sign in (("Left", 1), ("Right", -1)):
        path = ARM + "/AG105_" + side + "Pad/FingerPad"
        pts = np.array(UsdGeom.Mesh(stage.GetPrimAtPath(path)).GetPointsAttr().Get()) * 1000
        front = pts[pts[:, 1] > pts[:, 1].max() - .01]
        inside = front[sign*front[:, 0] > (sign*front[:, 0]).max() - .01]
        endpoints = inside[[inside[:, 2].argmin(), inside[:, 2].argmax()]]
        edges.append(predict(world(stage, path), endpoints))
    line = np.mean(edges, axis=0)
    dx, dy, _ = line[1] - line[0]
    if np.hypot(dx, dy) < 1:
        raise ValueError("No measurable tip seam in tabletop projection")
    return dict(endpoints_mm=line.tolist(), angle_to_front_deg=degrees(atan2(abs(dy), abs(dx))),
                inward_from_front_mm=(line[:, 1] + 540).tolist())


def main():
    stage = Usd.Stage.Open(str(SCENE))
    base = np.array(json.loads((PLATE/"base_to_world_mm.json").read_text()))
    DEST.mkdir(exist_ok=True)
    results = {}
    for path in sorted((ROOT/"poses").glob("P*.json")):
        data = json.loads(path.read_text())
        key = path.stem
        if data["arm"] != "Right":
            raise ValueError(path)
        links = arm_poses(stage, data, True)
        original, _ = add_tool(stage, links, data)
        rotated, gap = add_tool(stage, links, data, gripper_roll_deg=ROLL)
        np.testing.assert_allclose(rotated, original, rtol=0, atol=1e-5)
        tip = predict(base, rotated)
        name = key + "_fitted"
        snapshot(name, base, links, tip, TARGETS.get(key), out=DEST)
        saved = Usd.Stage.Open(str(DEST/(name+".usda")))
        row = dict(tip_mm=tip.tolist(), gap_mm=gap, roll_deg=ROLL)
        if key == "P6":
            previous = Usd.Stage.Open(str(PLATE/(name+".usda")))
            for part in ("G6_base", "G6_link6", "G6_link6/LB80_ForceSensor", "G6_link6/WristCameraMount"):
                np.testing.assert_allclose(world(saved, ARM+"/"+part), world(previous, ARM+"/"+part),
                                           atol=1e-5, rtol=0)
            np.testing.assert_allclose(tip, world(previous, "/World/Tip")[:3, 3], atol=1e-5, rtol=0)
            row.update(before=seam(previous), after=seam(saved),
                       reference_xy_mm=[600-126, -540], reference_z_mm=None,
                       planar_error_mm=float(np.linalg.norm(tip[:2]-[600-126, -540])))
        results[key] = row
        print(key, row)
    (DEST/"check.json").write_text(json.dumps(results, indent=2, allow_nan=False)+"\n")


if __name__ == "__main__":
    main()
