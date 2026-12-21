"""Turn Fast-RUA pixel choices into C6 targets using only RGB, known optics and USD meshes."""
import json
from itertools import product
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates
from scipy.spatial.transform import Rotation
from rua_harness.vision.cameras import Camera
from sim_ros2 import wrist_rgb
import views

HEAD_OFFSET_MM = 37.0
TABLE_MM = 800.
ROOT_MM = 847.


def project(cam, pixels, height_mm):
    # Invert both the display resize and the D455 distortion prior to plane intersection.
    xy = (np.reshape(pixels, (-1,2)) + .5) / 2 - .5
    rays = wrist_rgb.ray_map()
    uv = np.stack([map_coordinates(rays[...,i], xy.T[::-1], order=1, mode="nearest")
                   for i in range(2)], axis=1)
    p = cam.on_plane(uv, height_mm/1000)
    if not np.isfinite(p).all():
        raise ValueError("Pixel has no intersection with the workspace plane")
    return p[:,:2] * 1000


def tape_center(beam, cam, click):
    # Locate the four tabs surrounding the selected sheet, on the table plane.
    r,g,b = beam.astype(float).transpose(2,0,1)
    binary = (r>130) & (g>75) & (b<115) & (r>1.65*b)
    _, _, stats, centers = cv2.connectedComponentsWithStats(binary.astype("uint8"))
    tabs = centers[(stats[:,4]>10) & (stats[:,4]<200)]
    near = tabs[np.argsort(np.linalg.norm(2*tabs+.5-click,axis=1))[:4]]
    if len(near)!=4 or cv2.pointPolygonTest(cv2.convexHull(
            (2*near+.5).astype("f")), tuple(map(float, click)), False)<0:
        return project(cam, click, TABLE_MM)[0]
    return project(cam, 2*near+.5, TABLE_MM+.65).mean(axis=0)


def refine(arm, face, end, rgb, seed):
    """Local render-and-compare search. Keep the model's face and head direction fixed."""
    p = views.draw(face)
    cost = {}
    def compare(q):
        key = tuple(q)
        if key not in cost:
            x, y, yaw = q
            rot = Rotation.from_euler("ZYX", [yaw+(180 if end=="bottom" else 0), 0,
                                      180 if face=="down" else 0], degrees=True)
            pose = np.r_[x/1000, y/1000, ROOT_MM/1000, rot.as_quat()]
            data = views.matrices(face, arm[None], pose[None], np.zeros((1,4)), np.zeros(1))
            p.stdin.write(data.tobytes())
            p.stdin.flush()
            raw = p.stdout.read(424*480*4)
            img = np.frombuffer(raw, dtype=np.uint8).reshape(480,424,4)[:,:,:3].copy()
            cost[key] = cv2.norm(img, rgb, cv2.NORM_L2SQR) / rgb.size
        return cost[key]
    try:
        q = seed.copy()
        for step in [20, 10, 5, 2, 1, .5, .25, .125]:
            for _ in range(3):
                prev = q.copy()
                for k in range(3):
                    delta = np.eye(3)[k]*(step if k!=2 else min(7.5,step))
                    candidates = [v for v in (q, q+delta, q-delta) if abs(v[2])<=15]
                    q = min(candidates, key=compare)
                if np.array_equal(q, prev):
                    break
        return q, round(compare(q),4)
    finally:
        p.stdin.close()
        p.wait()


def localize(out, actions):
    arm = np.load(out/"park.npy")
    # Same camera mounting for both variants. Ignore the default toy transform.
    cal = views.cache["up"]
    link = np.eye(4)
    link[:3,3] = arm[6,:3]
    link[:3,:3] = Rotation.from_quat(arm[6,3:]).as_matrix()
    beam, wrist = [Camera(name, wrist_rgb.SOURCE_F, pose, *wrist_rgb.SOURCE)
                   for name,pose in (("beam",cal["beam"]),("wrist",link@cal["wrist"]))]
    assert actions and [r["frame"] for r in actions] == [f"rgb_{i}.png" for i in range(1,len(actions)+1)]
    for mode in ("direct","refined"):
        folder = out/mode
        folder.mkdir(exist_ok=True)
        targets=[]
        for action in actions:
            try:
                if "call" not in action:
                    raise ValueError(action["error"])
                call = action["call"]
                face, end, yaw = call["face"], call["end"], call["yaw"]
                head = project(wrist, call["head"], ROOT_MM)[0]
                axis = Rotation.from_euler("z", yaw, degrees=True).apply([1,0,0])[:2]
                origin = head + axis*(HEAD_OFFSET_MM if end=="top" else -HEAD_OFFSET_MM)
                pose = np.r_[origin,yaw]
                goal = project(beam, call["paper"], TABLE_MM)[0]
                mse = None
                if mode=="refined":
                    rgb = np.array(Image.open(out/action["frame"]))
                    pose,mse = refine(arm, face, end, rgb, pose)
                    goal = tape_center(rgb[:240], beam, call["paper"])
                targets.append(dict(pose=pose.tolist(), goal=goal.tolist(), face=face,
                                    head="left" if end=="top" else "right", rgb_mse=mse))
            except ValueError as exc:
                targets.append(dict(error=str(exc)))
            print(mode, targets[-1], flush=True)
        (folder/"targets.json").write_text(json.dumps(targets,indent=2))


def compare_orientations(out):
    """Separate diagnostic. The template tool may override the two predicted labels."""
    arm = np.load(out/"park.npy")
    targets = json.loads((out/"refined/targets.json").read_text())
    folder = out/"orientation"
    folder.mkdir(exist_ok=True)
    for i, target in enumerate(targets, 1):
        if "error" in target:
            continue
        image = np.array(Image.open(out/f"rgb_{i}.png"))
        candidates = [target.copy()]
        for face, end in product(("up","down"),("top","bottom")):
            head = "left" if end=="top" else "right"
            if (face,head) == (target["face"],target["head"]):
                continue
            pose, mse = refine(arm, face, end, image, np.array(target["pose"]))
            candidates.append(dict(pose=pose.tolist(),goal=target["goal"],face=face,
                                   head=head,rgb_mse=mse))
        targets[i-1] = dict(min(candidates,key=lambda c:c["rgb_mse"]), candidates=candidates)
        print("orientation",i,[(c["face"],c["head"],c["rgb_mse"]) for c in candidates],flush=True)
    (folder/"targets.json").write_text(json.dumps(targets,indent=2))


if __name__=="__main__":
    path=Path(sys.argv[1])
    if sys.argv[2:]==["--orientation"]:
        compare_orientations(path)
    else:
        localize(path, json.loads((path/"actions.json").read_text())["results"])
