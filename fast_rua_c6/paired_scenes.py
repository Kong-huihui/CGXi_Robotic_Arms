"""Generate development pairs or separate validation triples."""
import csv
import json
from pathlib import Path
import re
import shutil
import sys

import numpy as np
from scipy.spatial.transform import Rotation
from simulator import ROOT, LAYOUT, SCENES, stream, commands, render_inputs

# dx, inward, edge angle, template (up/left, down/right, up/right, down/left), fault
SETUPS = [
    (-20,  26,  -8, 1, "miss"), (21, 25,  6, 2, "slip"),
    ( 33,  58,   5, 3, "miss"), (-9, 62, -6, 4, "slip"),
    (  6, 100,  -9, 2, "miss"), (-33,103, 9, 1, "slip"),
    ( -9, 135,   7, 4, "miss"), (27,135,-10, 3, "slip"),
]

VALIDATION = [
    (-21,39,12,3), (34,35,-11,4), (-38,113,8,2), (32,95,-7,1),
]


def relocate(base, xy_mm, angle):
    """Rotate all four spring bodies and the plush around the same root."""
    scene = (SCENES/base["scene"]).read_text()
    old = np.array([base["x_mm"],base["y_mm"],847.])/1000
    new = np.array([*xy_mm,847.])/1000
    delta = Rotation.from_euler("z", angle-base["edge_deg"], degrees=True)
    def transform(m):
        a = np.fromstring(m[2], sep=",")
        if m[1].startswith("double3"):
            v = new + delta.apply(a-old)
        else:
            v = np.roll((delta*Rotation.from_quat(np.roll(a,-1))).as_quat(),1)
        return m[1] + "(" + ", ".join(f"{x:.16g}" for x in v) + ")"
    scene,n = re.subn(r"(double3 xformOp:translate = |quatd xformOp:orient:layout = )\(([^)]*)\)",
                      transform,scene)
    assert n == 10
    return scene


def make(out, validation=False):
    directory = out/"scenes"
    directory.mkdir()
    shutil.copyfile(SCENES/"closed_loop.py", directory/"closed_loop.py")
    path = ROOT/"sim_ros2/data/nailong_expand_1218/out/simulation/beam_camera_200/poses.csv"
    with path.open() as f:
        seen = [(float(p["x_mm"]),float(p["y_mm"])) for p in csv.DictReader(f)]
    assert len(seen)==200
    seen += [(p["x_mm"],p["y_mm"]) for p in LAYOUT["cases"]]
    if validation:
        seen += [(x-17,y-335) for x,y,*_ in SETUPS]
    setups = VALIDATION if validation else SETUPS
    cases = []
    for i,(dx,inward,angle,key,*_) in enumerate(setups,1):
        base = LAYOUT["cases"][key-1]
        xy = (dx-17, inward-335)
        distance = float(np.linalg.norm(np.array(seen)-xy,axis=1).min())
        assert distance>0 and abs(dx)<=40 and 0<=inward<=160 and abs(angle)<=15
        name = f"new{i}.usda"
        (directory/name).write_text(relocate(base,xy,angle))
        cases.append(dict(id=i,scene=name,x_mm=xy[0],y_mm=xy[1],dx_mm=dx,inward_mm=inward,
                          edge_deg=angle,face=base["face"],head=base["head"],
                          nearest_mm=round(distance,2),fault="none"))
    if validation:
        cases += [dict(c,fault=f) for f in ("miss","slip") for c in cases]
    else:
        cases.extend([dict(c,fault=s[-1]) for c,s in zip(cases,setups)])
    layout=dict(LAYOUT,cases=cases,validation=validation)
    (directory/"layout.json").write_text(json.dumps(layout,indent=2))
    return cases


def capture(out, validation=False):
    cases = make(out,validation)
    seq, limit = commands([{}]*len(cases))
    stream(out,out/"scenes/closed_loop.py",limit,len(cases),lambda step,obs:seq[:,:16])
    export_pairs(out,cases)


def export_pairs(out,cases):
    n=sum(c["fault"]=="none" for c in cases)
    with np.load(out/"start.npz") as state:
        for k in ["arms","plush","comp"]:
            a,*copies = np.split(state[k],len(cases)//n)
            for b in copies:
                np.testing.assert_allclose(a,b,atol=5e-5,rtol=0)
        render_inputs(out,state,cases[:n])


if __name__=="__main__":
    capture(Path(sys.argv[1]).resolve(),sys.argv[2:]==["validation"])
