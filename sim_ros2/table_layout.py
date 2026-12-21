"""Reconstruct the 2026-12-17 tabletop photograph in an isolated Isaac stage."""
import os
import time
import traceback
from pathlib import Path

import numpy as np

# Workcell metres. START is the plush root in XY, not a grasp point.
START = (-.017, -.335)
GOAL = (.422, -.335)
PAPER = (.155, .190)
TARGET = "/World/PaperGoal"


def marker(stage, table):
    from pxr import Gf, Sdf, UsdGeom, UsdShade

    root = UsdGeom.Xform.Define(stage, TARGET)
    root.AddTranslateOp().Set(Gf.Vec3d(*GOAL, table))

    def material(name, color):
        mat = UsdShade.Material.Define(stage, TARGET + "/" + name)
        shader = UsdShade.Shader.Define(stage, mat.GetPath().AppendChild("Surface"))
        shader.CreateIdAttr("UsdPreviewSurface")
        shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color))
        shader.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(.82)
        shader.CreateOutput("surface", Sdf.ValueTypeNames.Token)
        mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
        return mat

    def sheet(name, xy, z, size, angle, mat):
        obj = UsdGeom.Cube.Define(stage, TARGET + "/" + name)
        obj.CreateSizeAttr(1.)
        obj.CreateExtentAttr([(-.5,)*3, (.5,)*3])
        obj.AddTranslateOp().Set(Gf.Vec3d(*xy, z))
        obj.AddRotateZOp().Set(angle)
        obj.AddScaleOp().Set(Gf.Vec3f(*size, .0003))
        UsdShade.MaterialBindingAPI.Apply(obj.GetPrim()).Bind(mat)

    # Visual only. The worktop remains the sole support collider.
    sheet("Paper", (0., 0.), .00015, PAPER, 0., material("White", (.92, .91, .87)))
    tape = material("Yellow", (.96, .47, .002))
    # The front-right patch is shorter and turned clockwise in the photo.
    sheet("BackLeft", (-.080, .097), .00050, (.084, .045), 38., tape)
    sheet("BackRight", (.081, .094), .00050, (.071, .043), -39., tape)
    sheet("FrontLeft", (-.069, -.100), .00050, (.089, .047), -43., tape)
    sheet("FrontRight", (.081, -.097), .00050, (.056, .050), -26., tape)


def cameras(stage):
    from pxr import Gf, UsdGeom

    def camera(name, matrix, aperture, aspect, focal):
        cam = UsdGeom.Camera.Define(stage, "/World/" + name)
        cam.CreateHorizontalApertureAttr(aperture)
        cam.CreateVerticalApertureAttr(aperture/aspect)
        cam.CreateFocalLengthAttr(focal)
        cam.CreateClippingRangeAttr(Gf.Vec2f(.01, 10.))
        cam.AddTransformOp().Set(matrix)
        return str(cam.GetPath())

    top = Gf.Matrix4d().SetTranslate(Gf.Vec3d(.206, -.330, 1.660))
    top_path = camera("LayoutTop", top, 8.6, 1.8, 20.)
    UsdGeom.Camera.Get(stage, top_path).CreateProjectionAttr("orthographic")
    # Fit of the front screw row, rear grooves and right support. Camera
    # basis is right, up, back. Focal length is in the same units as aperture.
    eye = Gf.Vec3d(.17627, -.74054, 1.38507)
    view = Gf.Matrix4d().SetLookAt(eye, eye + Gf.Vec3d(.022278, .612616, -.790067),
                                  Gf.Vec3d(-.028060, .790335, .612032))
    return [(top_path, (1800, 1000)),
            (camera("LayoutPhoto", view.GetInverse(), 36.69, 4/3, 26.071), (1800, 1350))]


def capture(views, folder):
    import cv2
    import omni.replicator.core as rep

    products = []
    for path, resolution in views:
        product = rep.create.render_product(path, resolution)
        rgb = rep.AnnotatorRegistry.get_annotator("rgb")
        rgb.attach(product)
        products.append((path, product, rgb))
    for _ in range(4):
        rep.orchestrator.step(delta_time=0., rt_subframes=4, pause_timeline=True)
    for path, product, rgb in products:
        frame = rgb.get_data()[:, :, :3]
        dest = folder / (path.split("/")[-1] + ".png")
        if np.ptp(frame) < 16 or not cv2.imwrite(str(dest), frame[:, :, ::-1]):
            raise RuntimeError(f"Capture failed for {path}")
        rgb.detach(product)


def show(sim):
    from pxr import Usd, UsdGeom
    from sim_ros2 import flat_toy as toy, pico_right as right

    ctx = sim.omni.usd.get_context()
    if not ctx.open_stage(str(sim.SCENE)):
        raise RuntimeError(sim.SCENE)
    stage = ctx.get_stage()
    with Usd.EditContext(stage, stage.GetSessionLayer()):
        guard = right.prepare(stage)
        toy.build(stage, guard.table, resting=True, start=START)
        marker(stage, guard.table)
        views = cameras(stage)
        # The parked wrist obscures the paper. Keep it in the workcell file.
        folder = Path(os.environ["CGXI_ROS_OUTPUT"])
        if sim.CHECK:
            dest = folder / "TableLayout.usd"
            if not stage.Export(str(dest)):
                raise RuntimeError(dest)
            saved = Usd.Stage.Open(str(dest))
            cache = UsdGeom.XformCache()
            for path, xy, z in [(toy.TOY, START, .8474), (TARGET, GOAL, .800)]:
                pos = cache.GetLocalToWorldTransform(saved.GetPrimAtPath(path)).ExtractTranslation()
                np.testing.assert_allclose(pos, [*xy, z], atol=1e-6)
                print("LAYOUT_MM", path, np.round(np.array(pos)*1000, 2), flush=True)
        UsdGeom.Imageable(stage.GetPrimAtPath(right.ARM)).MakeInvisible()
    for _ in range(15):
        sim.app.update()
    if sim.CHECK:
        capture(views, folder)
        print("TABLE_LAYOUT_READY", folder, flush=True)
    else:
        from omni.kit.viewport.utility import get_active_viewport
        vp = get_active_viewport()
        vp.camera_path = views[0][0]
        vp.display_options = 0
        while sim.app.is_running():
            sim.app.update()
            time.sleep(.025)


if __name__ == "__main__":
    import g6_live as sim

    try:
        show(sim)
    except Exception:
        traceback.print_exc()
        os._exit(1)
    sim.app.close()
