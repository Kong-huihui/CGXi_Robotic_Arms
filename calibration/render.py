"""Capture static inspection layers. Run from render.sh with networking disabled."""
import os
import traceback
from pathlib import Path

root = Path(__file__).resolve().parent / "results"
layers = sorted(root.glob(os.environ.get("POSE_FILTER", "P*") + ".usda"))
if not layers:
    raise FileNotFoundError(root)
print("Rendering", layers, flush=True)

from isaacsim import SimulationApp

app = SimulationApp({
    "headless": True, "disable_viewport_updates": False,
    "width": 1200, "height": 840, "multi_gpu": False,
    "extra_args": ["--/app/extensions/registryEnabled=false", "--/app/enableTelemetry=false",
                   "--/app/runLoops/main/rateLimitEnabled=false"],
})
try:
    import asyncio
    import time
    import omni.usd
    from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport
    from isaacsim.core.utils.viewports import set_camera_view
    from pxr import UsdGeom

    for path in layers:
        ctx = omni.usd.get_context()
        if not ctx.open_stage(str(path)):
            raise RuntimeError(path)
        for _ in range(12):
            app.update()
        viewport = get_active_viewport()
        viewport.updates_enabled = True
        viewport.camera_path = "/OmniverseKit_Persp"
        stage = ctx.get_stage()
        target = stage.GetPrimAtPath("/World/Tip")
        tip = UsdGeom.XformCache().GetLocalToWorldTransform(target).ExtractTranslation()
        cameras = [("", [1.58, -2.18, 1.60], [.30, -.11, 1.20])]
        if path.stem.endswith("_fitted") and not stage.GetPrimAtPath("/World/Reference"):
            cameras.extend([
                ("_front", [.18, -2.48, 1.33], [.18, -.12, 1.23]),
                ("_side", [2.40, -.27, 1.28], [.33, -.14, 1.21]),
            ])
        if "original" not in path.stem:
            look = [tip[0], tip[1], (tip[2]+.80)/2]
            cameras.append(("_detail", [look[0]+.23, look[1]-.34, look[2]+.10], look))
        for suffix, eye, look in cameras:
            set_camera_view([float(v) for v in eye], [float(v) for v in look], viewport_api=viewport)
            for _ in range(32):
                app.update()
            dest = path.with_name(path.stem+suffix+".png")
            before = dest.stat().st_mtime_ns if dest.exists() else None
            job = capture_viewport_to_file(viewport, file_path=str(dest))
            done = asyncio.ensure_future(job.wait_for_result())
            for _ in range(1000):
                app.update()
                time.sleep(.003)
                if done.done() and dest.exists() and dest.stat().st_mtime_ns != before:
                    if dest.read_bytes()[-8:-4] == b"IEND":
                        done.result()
                        print("CAPTURED", dest, flush=True)
                        break
            else:
                raise RuntimeError((dest,done,viewport.resolution,dest.exists()))
except Exception:
    traceback.print_exc()
    raise
else:
    app.close()
