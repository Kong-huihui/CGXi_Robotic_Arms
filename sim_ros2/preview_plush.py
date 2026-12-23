"""Create a standalone plush USD and two studio views without running a timeline."""
import time
import os
from pathlib import Path
import traceback

from isaacsim import SimulationApp

app = SimulationApp({"headless":True, "width":1800, "height":780, "multi_gpu":False,
    "disable_viewport_updates":False, "anti_aliasing":1,
    "extra_args":["--/app/extensions/registryEnabled=false","--/app/enableTelemetry=false",
                  "--/app/runLoops/main/rateLimitEnabled=false"]})

import numpy as np
import omni.timeline
import omni.usd
import asyncio
from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdPhysics, UsdShade
from scipy.spatial.transform import Rotation
from plush import ASSET_PLUSH, FILL
from sim_ros2.flat_toy import build, TOY, LINKS, SUPPORT, START

OUT = Path(__file__).resolve().parent/"preview"


def export():
    src = Usd.Stage.Open(str(ASSET_PLUSH))
    src.SetEditTarget(src.GetSessionLayer())
    build(src, .8)
    flat = src.Flatten(False)
    asset = Usd.Stage.CreateInMemory()
    asset.SetDefaultPrim(UsdGeom.Xform.Define(asset,"/World").GetPrim())
    UsdGeom.SetStageUpAxis(asset, "Z")
    UsdGeom.SetStageMetersPerUnit(asset, 1.)
    for path in (TOY,FILL):
        assert Sdf.CopySpec(flat,path,asset.GetRootLayer(),path)
    base = np.r_[START,.8+SUPPORT+.0004]
    for path in (TOY,*LINKS):
        attr = asset.GetPrimAtPath(path).GetAttribute("xformOp:translate")
        attr.Set(Gf.Vec3d(*(np.asarray(attr.Get())-base)))
    shapes = []
    for p in asset.Traverse():
        if p.IsA(UsdGeom.Mesh):
            pts = np.asarray(p.GetAttribute("points").Get())
            assert np.isfinite(pts).all()
            if p.HasAPI(UsdPhysics.CollisionAPI):
                assert p.GetAttribute("physics:approximation").Get()=="convexHull"
                shapes.append(p.GetName())
        if p.IsA(UsdPhysics.PrismaticJoint):
            assert p.GetAttribute("physics:axis").Get()=="Y"
            targets = p.GetRelationship("physics:body1").GetTargets()
            anchor = asset.GetPrimAtPath(targets[0]).GetAttribute("xformOp:translate").Get()
            np.testing.assert_allclose(p.GetAttribute("physics:localPos0").Get(),anchor,atol=1.e-7)
    assert len(shapes)==14, shapes
    print("STATIC_HULLS",shapes,flush=True)
    path = OUT/"yellow_plush.usdc"
    assert asset.GetRootLayer().Export(str(path))
    return path


def studio(path):
    ctx = omni.usd.get_context()
    ctx.new_stage()
    stage = ctx.get_stage()
    UsdGeom.SetStageUpAxis(stage,"Z")
    UsdGeom.SetStageMetersPerUnit(stage,1.)
    # Only visible mesh prims and materials enter the studio, no rigid bodies.
    source = Usd.Stage.Open(str(path))
    UsdGeom.Xform.Define(stage,"/World")
    UsdGeom.Xform.Define(stage,TOY)
    for p in source.GetPrimAtPath(TOY).GetChildren():
        if p.GetName()=="Looks" or (p.IsA(UsdGeom.Mesh) and not p.HasAPI(UsdPhysics.CollisionAPI)):
            assert Sdf.CopySpec(source.GetRootLayer(),p.GetPath(),stage.GetRootLayer(),p.GetPath())
    root = UsdGeom.Xformable(stage.GetPrimAtPath(TOY))
    xf = [root.AddTransformOp()]
    for i in (1,2):
        obj = UsdGeom.Xform.Define(stage,"/World/Copy"+str(i))
        obj.GetPrim().GetReferences().AddInternalReference(TOY)
        xf.append(obj.GetOrderedXformOps()[0])
    ground = UsdGeom.Cube.Define(stage,"/World/Base")
    ground.CreateSizeAttr(1.)
    ground.AddTranslateOp().Set((0.,0., .95))
    ground.AddScaleOp().Set((50.,50.,.10))
    ground.CreateDisplayColorAttr([(.235,.32,.36)])
    from sim_ros2.plush_surface import material
    floor = material(stage,"Studio",(.38,.46,.49))
    UsdShade.MaterialBindingAPI.Apply(ground.GetPrim()).Bind(floor)
    wall = UsdGeom.Cube.Define(stage,"/World/Backdrop")
    wall.CreateSizeAttr(1.)
    wall.AddTranslateOp().Set((0.,.67,1.5))
    wall.AddScaleOp().Set((10.,.1,2.))
    UsdShade.MaterialBindingAPI.Apply(wall.GetPrim()).Bind(floor)
    sky = UsdLux.DomeLight.Define(stage,"/World/Sky")
    sky.CreateIntensityAttr(740.)
    for i,(pos,strength,size) in enumerate([((-.32,-.36,1.52),295.,.20),((.18,.30,1.45),265.,.18)]):
        light = UsdLux.SphereLight.Define(stage,"/World/Light"+str(i))
        light.CreateIntensityAttr(strength)
        light.CreateRadiusAttr(size)
        light.AddTranslateOp().Set(pos)
    camera = UsdGeom.Camera.Define(stage,"/World/Camera")
    camera.CreateFocalLengthAttr(78.)
    camera.CreateHorizontalApertureAttr(36.)
    camera.CreateClippingRangeAttr((.01,30.))
    camera.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(
        Gf.Vec3d(0,-1.15,1.158),Gf.Vec3d(0,0,1.086),Gf.Vec3d(0,0,1)).GetInverse())
    for _ in range(20):
        app.update()
    vp = get_active_viewport()
    vp.updates_enabled = True
    vp.display_options = 0
    vp.camera_path = "/World/Camera"
    base = np.array([[0,1,0],[0,0,-1],[-1,0,0]])
    for name,angles in (("portrait",[(0,0,0),(-55,0,0),(180,0,0)]),
                        ("profile",[(90,0,0),(-90,0,0),(0,-96,0)])):
        for i,(yaw,tilt,roll) in enumerate(angles):
            mat = np.eye(4)
            mat[:3,:3] = Rotation.from_euler("ZYX",[yaw,roll,tilt],degrees=True).as_matrix()@base
            mat[:3,3] = [(i-1)*.172,0,1.085]
            xf[i].Set(Gf.Matrix4d(mat.T.tolist()))
        for _ in range(45):
            app.update()
        dest = OUT/(name+".png")
        old = dest.stat().st_mtime_ns if dest.exists() else None
        job = capture_viewport_to_file(vp,file_path=str(dest))
        done = asyncio.ensure_future(job.wait_for_result())
        for _ in range(1200):
            time.sleep(.006)
            app.update()
            if done.done() and dest.exists() and dest.stat().st_mtime_ns!=old and dest.read_bytes()[-8:-4]==b"IEND":
                done.result()
                print("STATIC_VIEW",dest,flush=True)
                break
        else:
            raise RuntimeError((name,done,app.is_running(),vp.camera_path,vp.resolution,dest))
        assert omni.timeline.get_timeline_interface().is_stopped()


try:
    studio(export())
except Exception:
    traceback.print_exc()
    os._exit(1)
app.close()
