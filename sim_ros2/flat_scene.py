"""Inspect the calibrated workcell without starting a controller or timeline."""
import os
import time
import traceback
from pathlib import Path
import g6_live as sim
import asyncio
from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport
from sim_ros2.flat_pick import prepare, side_camera


def save_views(stage, overview, folder):
    import cv2
    import omni.replicator.core as rep
    from sim_ros2 import wrist_rgb
    from workcell_cameras import CAMERAS

    path = wrist_rgb.render_camera(stage, CAMERAS["Right wrist"])
    product = rep.create.render_product(path, wrist_rgb.SOURCE)
    rgb = rep.AnnotatorRegistry.get_annotator("rgb")
    rgb.attach(product)
    wide = rep.create.render_product(overview, (1440, 900))
    wide_rgb = rep.AnnotatorRegistry.get_annotator('rgb')
    wide_rgb.attach(wide)
    for _ in range(4):
        rep.orchestrator.step(delta_time=0., rt_subframes=4, pause_timeline=True)
    wide_frame = wide_rgb.get_data()[:, :, :3]
    if wide_frame.max() - wide_frame.min() < 16 or not cv2.imwrite(str(folder/"workcell.png"), wide_frame[:, :, ::-1]):
        raise RuntimeError("Overview capture failed")
    frame = wrist_rgb.Sensor().read(rgb.get_data())
    if frame.max() - frame.min() < 16 or not cv2.imwrite(str(folder/"wrist.png"), frame[:, :, ::-1]):
        raise RuntimeError("Wrist RGB capture failed")


def show():
    ctx = sim.omni.usd.get_context()
    if not ctx.open_stage(str(sim.SCENE)):
        raise RuntimeError(sim.SCENE)
    stage = ctx.get_stage()
    prepare(stage)
    timeline = sim.omni.timeline.get_timeline_interface()
    for _ in range(15):
        sim.app.update()
    vp = get_active_viewport()
    if sim.CHECK:
        # The two positions overlap when viewed along tool X. Show the
        # horizontal offset without changing any of the recording cameras.
        from pxr import Gf, UsdGeom
        camera = UsdGeom.Camera.Define(stage, "/World/ParkOverview")
        camera.CreateHorizontalApertureAttr(20.96)
        camera.CreateVerticalApertureAttr(13.10)
        camera.CreateFocalLengthAttr(26.)
        camera.CreateClippingRangeAttr(Gf.Vec2f(.01, 20.))
        view = Gf.Matrix4d().SetLookAt(Gf.Vec3d(.56, -1.21, 1.23),
                                       Gf.Vec3d(.22, -.39, .942), Gf.Vec3d(0, 0, 1))
        camera.AddTransformOp().Set(view.GetInverse())
        folder = Path(os.environ["CGXI_ROS_OUTPUT"])
        save_views(stage, str(camera.GetPath()), folder)
        print("FLAT_SCENE_READY", folder/"workcell.png", folder/"wrist.png", flush=True)
        return
    else:
        side_camera(stage, vp)
    for _ in range(40):
        sim.app.update()
    assert timeline.is_stopped()
    dest = Path(os.environ["CGXI_ROS_OUTPUT"])/"workcell.png"
    job = capture_viewport_to_file(vp,file_path=str(dest))
    done = asyncio.ensure_future(job.wait_for_result())
    for _ in range(500):
        sim.app.update()
        time.sleep(.005)
        if done.done() and dest.exists() and dest.read_bytes()[-8:-4]==b"IEND":
            done.result()
            print("FLAT_SCENE_READY",dest,flush=True)
            break
    else:
        raise RuntimeError("Workcell preview capture failed")
    while sim.app.is_running():
        sim.app.update()
        time.sleep(.025)


try:
    show()
except Exception:
    traceback.print_exc()
    os._exit(1)
sim.app.close()
