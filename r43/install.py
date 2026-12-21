"""Install R43 CAD in a driven G6 USD, keeping its bodies, joints and contact pads."""
from pathlib import Path

import numpy as np
from pxr import Gf, UsdGeom, UsdShade, Vt

from .links import A, B0, C0, F, G0, SIDES, groups, poses

GEOMETRY = Path(__file__).with_name("geometry.npz")
WRIST = {
    "Arm_Base_0": ("ArmBase", "Aluminium"),
    "Rear_0": ("RearClamp", "Aluminium"),
    "D455_Solid_0": ("D455", "Graphite"),
    "D455_Solid_1": ("FrontGlass", "Glass"),
    "USB_C_16x10x30_Est_0": ("EstimatedPlug", "Graphite"),
    "Cable_D5_R35_Est_0": ("EstimatedCable", "Graphite"),
    **{f"Screw_{i}_0": (f"Screw{i}", "Steel") for i in range(4)},
}
JAW = {
    "Rocker": (A, [(10, "Lever", "Steel"), (2, "Pivot", "Aluminium")]),
    "Crank": (B0, [(13, "LowerLink", "Steel")]),
    "OuterLink": (B0, [(4, "Bar", "Aluminium")]),
    "Tube": (F, [(15, "Sleeve", "Steel"), (6, "Collar", "Aluminium")]),
    "Rod": (G0, [(3, "Piston", "Aluminium")]),
    "Carrier": (C0, [(14, "Bracket", "Steel"), (5, "RodPin", "Aluminium"),
                     (7, "BarPin", "Aluminium")]),
}


def mesh(stage, path, source, points, indices, mat):
    shape = UsdGeom.Mesh.Define(stage, path)
    xyz = Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(points*.001, dtype=np.float32))
    shape.CreatePointsAttr(xyz)
    shape.CreateSubdivisionSchemeAttr("none")
    shape.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(np.full(len(indices), 3, np.int32)))
    shape.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(indices.ravel()))
    shape.CreateExtentAttr(shape.ComputeExtent(xyz))
    shape.GetPrim().SetDocumentation("R43_SW_Closed.step / " + source)
    UsdShade.MaterialBindingAPI.Apply(shape.GetPrim()).Bind(mat)


def wrist(stage, mount, left, materials, cad):
    # The mating face is 10 mm above the link origin. Keep each wrist's
    # original mounting side. Both orientations are proper rotations.
    s = -1 if left else 1
    base = UsdGeom.Xform.Define(stage, mount)
    base.AddTransformOp().Set(Gf.Matrix4d(0, s, 0, 0, s, 0, 0, 0, 0, 0, -1, 0, 0, 0, .010, 1))
    for source, (name, material) in WRIST.items():
        mesh(stage, mount+"/"+name, source, cad[source], cad[source+"_tri"], materials[material])

    # Centre between the D455 front apertures, just ahead of the front plane.
    # Retain the existing simulation intrinsics. This is not a hand-eye calibration.
    axis = np.array([0., 1., -3.]) / np.sqrt(10)
    front = max(np.max(cad[key] @ axis) for key in ("D455_Solid_0", "D455_Solid_1"))
    eye = (np.array([0., -90., -30.]) + axis*(front+.1))*.001
    view = Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye), Gf.Vec3d(*(eye+axis)), Gf.Vec3d(0, -3, -1))
    UsdGeom.Xform.Define(stage, mount+"/Head").AddTransformOp().Set(view.GetInverse())


def guide(stage, path, sign, lo, hi):
    # BBoxCache includes 'guide' during both planning and feedback. Enclose
    # the complete linkage excursion in the parent frame, even before play.
    box = UsdGeom.Cube.Define(stage, path+"/Sweep")
    box.CreateSizeAttr(1.)
    box.CreateExtentAttr([Gf.Vec3f(-.5), Gf.Vec3f(.5)])
    box.CreatePurposeAttr("guide")
    low, high = np.array(lo), np.array(hi)
    box.AddTranslateOp().Set(Gf.Vec3d(*((low+high)*.0005*[sign, 1, 1])))
    box.AddScaleOp().Set(Gf.Vec3f(*((high-low)*.001)))


def gripper(stage, arm, materials, cad):
    grip = stage.GetPrimAtPath(arm+"/LB80_ToolSide/AG105_145")
    grip.SetDocumentation("AG-105-145 with R43 passive linkage visuals. Parallel pad drives and original contacts.")
    for side, sign in SIDES:
        paths = groups(arm, side)
        paths["Carrier"] = arm+"/AG105_"+side+"Pad/R43"
        fixed, swing = (paths[key].rsplit("/", 1)[0] for key in ("Rocker", "OuterLink"))
        for path in (fixed, swing, paths["Carrier"]):
            if stage.GetPrimAtPath(path):
                stage.RemovePrim(path)
            UsdGeom.Xform.Define(stage, path)
        guide(stage, fixed, sign, (0, -30, -22), (62, 65, 22))
        guide(stage, swing, sign, (-7, -41, -15), (98, 67, 15))
        rest = poses(0., 0., sign)
        for key, (pivot, parts) in JAW.items():
            path = paths[key]
            if key in rest:
                UsdGeom.Xform.Define(stage, path).AddTransformOp().Set(rest[key])
            for i, name, material in parts:
                source = "AG_Closed_" + ("A" if sign < 0 else "B") + f"_{i}"
                x, y, z = cad[source].T.astype(float)
                # R43 flange frame to native AG frame, then centre on the pin.
                points = np.column_stack((x-sign*pivot.real, -z-105.007-pivot.imag, y))
                mesh(stage, path+"/"+name, source, points, cad[source+"_tri"], materials[material])


def install(stage, mount, left, materials):
    with np.load(GEOMETRY, allow_pickle=False) as cad:
        wrist(stage, mount, left, materials, cad)
        gripper(stage, mount.split("/G6_link6/")[0], materials, cad)
