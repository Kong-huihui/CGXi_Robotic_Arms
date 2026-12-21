"""Tessellate only the missing R43/AG-105 solids. Offline build with cadquery-ocp."""
from hashlib import sha256
from pathlib import Path
import re

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "R43_SW_Closed.step"
DIGEST = "2ed4535bde4041f10c33479fb2d1bb03d173399c259e19cd52f73eb9cc07f6fc"


def explore(shape, kind):
    explorer = TopExp_Explorer(shape, kind)
    while explorer.More():
        yield explorer.Current()
        explorer.Next()


def triangulate(solid):
    mesh = BRepMesh_IncrementalMesh(solid, .055, False, .20, True)
    if not mesh.IsDone():
        raise ValueError("Tessellation failed")
    points, triangles = [], []
    for face in explore(solid, TopAbs_FACE):
        loc = TopLoc_Location()
        data = BRep_Tool.Triangulation_s(TopoDS.Face_s(face), loc)
        if data is None:
            raise ValueError("Missing STEP face triangulation")
        xf = loc.Transformation()
        start = len(points) - 1
        points.extend(data.Node(i).Transformed(xf).Coord() for i in range(1, data.NbNodes()+1))
        reverse = face.Orientation() == TopAbs_REVERSED
        for i in range(1, data.NbTriangles()+1):
            a, b, c = data.Triangle(i).Get()
            order = (a, c, b) if reverse else (a, b, c)
            triangles.append(tuple(index + start for index in order))
    return np.asarray(points, dtype=np.float32), np.asarray(triangles, dtype=np.int32)


def build():
    # One flat AP214 representation. Refuse silently remapping parts on export changes.
    data = SOURCE.read_bytes()
    if sha256(data).hexdigest() != DIGEST:
        raise ValueError("R43 STEP changed. Check the solid map and pivot registration.")
    text = data.decode(errors="replace")
    names = dict(re.findall(r"#(\d+)\s*=\s*(?:MANIFOLD_SOLID_BREP|BREP_WITH_VOIDS)\s*\(\s*'([^']*)'", text))
    root = text.split("#10 = ADVANCED_BREP_SHAPE_REPRESENTATION")[1].split(";")[0]
    order = [names[key] for key in re.findall(r"#(\d+)", root) if key in names]
    reader = STEPControl_Reader()
    if reader.ReadFile(str(SOURCE)) != IFSelect_RetDone or not reader.TransferRoots():
        raise ValueError(SOURCE)
    solids = list(explore(reader.OneShape(), TopAbs_SOLID))
    if len(solids) != len(order) or len(order) != 60:
        raise ValueError("Unexpected R43 solid count")
    # Exclude Wrist_Proxy, M3_CLEARANCE_ONLY, and all parts in the driven model.
    parts = [0, 1, 2, 3, 12, 13, 14, 15, 33, 34]
    parts += [base+i for base in (16, 35) for i in (2, 3, 4, 5, 6, 7, 10, 13, 14, 15)]
    arrays = {}
    for i in parts:
        name = order[i]
        arrays[name], arrays[name+"_tri"] = triangulate(solids[i])
        print(name, len(arrays[name+"_tri"]))
    np.savez_compressed(HERE / "geometry.npz", **arrays)


if __name__ == "__main__":
    build()
