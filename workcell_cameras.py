"""Build the three USD cameras and their visual mounts. All distances are metres."""
from pathlib import Path

from pxr import Gf, Usd, UsdGeom, UsdShade, Sdf

ROOT = Path(__file__).resolve().parent
SCENES = ("CGXi_Dual_G6_IsaacSim.usd", "CGXi_MilkFrog_IsaacSim.usd", "CGXi_YellowToy_Handoff.usd")
WIDE = ([-.38, -2.38, 1.61], [.025, -.17, 1.22])
CLOSE = ([-.12, -1.08, 1.20], [.025, -.272, .993])
MOUNTS = {
    "Left wrist": "/World/LeftArm/G6_link6/WristCameraMount",
    "Right wrist": "/World/RightArm/G6_link6/WristCameraMount",
    "Overhead": "/World/ProfileFrame/UpperFrame/TopCrossmember/CameraMount",
}
CAMERAS = {name: path + "/Head/" + name.title().replace(" ", "") + "Camera"
           for name, path in MOUNTS.items()}


def select_view(name, frog=False):
    """Change only on initial opening or an explicit request, never on replay."""
    from isaacsim.core.utils.viewports import set_camera_view
    from omni.kit.viewport.utility import get_active_viewport

    viewport = get_active_viewport()
    if name in CAMERAS:
        viewport.camera_path = CAMERAS[name]
        return
    viewport.camera_path = "/OmniverseKit_Persp"
    if name == "Wide":
        shot = WIDE
    elif name == "Close up":
        shot = ([-.22, -.770, 1.083], [-.08, -.265, .978]) if frog else CLOSE
    else:
        raise ValueError(name)
    set_camera_view(*shot, viewport_api=viewport)


def add_cameras(stage):
    """Parent the optics to the actual links. No masses, joints or contact shapes."""
    from r43.install import install

    materials = {}
    for name, color, metallic in (
        ("Aluminium", (.53, .59, .64), .68),
        ("Graphite", (.032, .045, .059), .45), ("Steel", (.21, .25, .29), .7),
        ("Teal", (.015, .43, .40), .28), ("Glass", (.005, .021, .043), .4),
    ):
        path = "/World/CameraMaterials/" + name
        material = UsdShade.Material.Define(stage, path)
        shader = UsdShade.Shader.Define(stage, path + "/Surface")
        shader.CreateIdAttr("UsdPreviewSurface")
        shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color))
        shader.CreateInput("metallic", Sdf.ValueTypeNames.Float).Set(metallic)
        shader.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(.1 if name == "Glass" else .37)
        material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
        materials[name] = material

    def finish(shape, center, material):
        shape.AddTranslateOp().Set(Gf.Vec3d(*center))
        UsdShade.MaterialBindingAPI.Apply(shape.GetPrim()).Bind(materials[material])

    def box(path, center, dimensions, material):
        shape = UsdGeom.Cube.Define(stage, path)
        shape.CreateSizeAttr(1.)
        shape.CreateExtentAttr([Gf.Vec3f(-.5), Gf.Vec3f(.5)])
        finish(shape, center, material)
        shape.AddScaleOp().Set(Gf.Vec3f(*dimensions))

    def cylinder(path, center, radius, height, material):
        shape = UsdGeom.Cylinder.Define(stage, path)
        shape.CreateRadiusAttr(radius)
        shape.CreateHeightAttr(height)
        half = Gf.Vec3f(radius, radius, height / 2.)
        shape.CreateExtentAttr([-half, half])
        finish(shape, center, material)

    for name, mount in MOUNTS.items():
        parent = stage.GetPrimAtPath(mount.rsplit("/", 1)[0])
        if not parent:
            raise ValueError(f"Missing mount parent for {name}")
        if stage.GetPrimAtPath(mount):
            stage.RemovePrim(mount)
        overhead = name == "Overhead"
        if overhead:
            base = UsdGeom.Xform.Define(stage, mount)
            # Both the clamp and optical centre sit under the crossmember midpoint.
            base.AddTranslateOp().Set(Gf.Vec3d(0, 0, -.040))
            box(mount + "/Base", (0, 0, -.004), (.082, .056, .008), "Steel")
            box(mount + "/TiltBlock", (0, .007, -.022), (.030, .031, .030), "Graphite")
            for i, x in enumerate((-.031, .031)):
                cylinder(mount + f"/Bolt{i}", (x, 0, -.009), .004, .004, "Graphite")
            eye, aim, up = (0, 0, -.061), (0, -.372, -1.05), (0, 1, 0)

            # USD cameras look along local -Z, with image up along +Y.
            head = mount + "/Head"
            pose = Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye), Gf.Vec3d(*aim), Gf.Vec3d(*up)).GetInverse()
            UsdGeom.Xform.Define(stage, head).AddTransformOp().Set(pose)
            box(head + "/Housing", (0, 0, .020), (.046, .030, .024), "Graphite")
            box(head + "/Bezel", (0, 0, .008), (.044, .028, .003), "Steel")
            cylinder(head + "/Barrel", (0, 0, .005), .0105, .006, "Graphite")
            cylinder(head + "/Rim", (0, 0, .0025), .009, .002, "Teal")
            cylinder(head + "/Lens", (0, 0, .0015), .0078, .001, "Glass")
            cylinder(head + "/Indicator", (.016, .007, .006), .0016, .002, "Teal")
        else:
            install(stage, mount, name == "Left wrist", materials)
        camera = UsdGeom.Camera.Define(stage, CAMERAS[name])
        camera.CreateProjectionAttr(UsdGeom.Tokens.perspective)
        camera.CreateHorizontalApertureAttr(20.96)
        camera.CreateVerticalApertureAttr(13.10)
        camera.CreateFocalLengthAttr(11.3 if overhead else 15.8)
        camera.CreateFocusDistanceAttr(1.1 if overhead else .286)
        camera.CreateClippingRangeAttr(Gf.Vec2f(.008, 20.))
        camera.CreateFStopAttr(0.)
    layer = stage.GetRootLayer()
    data = layer.customLayerData
    data["cameraSettings"] = {"Perspective": {"position": Gf.Vec3d(*WIDE[0]), "target": Gf.Vec3d(*WIDE[1])},
                              "boundCamera": "/OmniverseKit_Persp"}
    layer.customLayerData = data


def check_views(app, loop, timeline, output):
    """Inspect all three mounted cameras in a separate, headless viewport."""
    import asyncio
    from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport
    from handoff import HandoffDisplay

    output.mkdir(exist_ok=True)
    viewport = get_active_viewport()

    def pose(path):
        return UsdGeom.Xformable(viewport.stage.GetPrimAtPath(path)).ComputeLocalToWorldTransform(
            Usd.TimeCode.Default())

    def capture(name, suffix=""):
        select_view(name)
        for _ in range(18):
            app.update()
        assert str(viewport.camera_path) == CAMERAS.get(name, "/OmniverseKit_Persp")
        path = output / (name.lower().replace(" ", "_") + suffix + ".png")
        previous = path.stat().st_mtime_ns if path.exists() else None
        job = capture_viewport_to_file(viewport, file_path=str(path))
        done = asyncio.ensure_future(job.wait_for_result())
        # The renderer can finish before the asynchronous PNG writer.
        for _ in range(240):
            app.update()
            if done.done() and path.exists() and path.stat().st_mtime_ns != previous:
                if path.stat().st_size > 12:
                    with path.open("rb") as stream:
                        stream.seek(-8, 2)
                        if stream.read(4) == b"IEND":
                            break
        else:
            raise RuntimeError(f"Did not finish capturing {name}")
        done.result()
        assert path.stat().st_size > 10000
        print("CAMERA_IMAGE", path, flush=True)

    select_view("Wide")
    display = HandoffDisplay(loop.ctrl)
    loop.pick = display.pick
    for _ in range(4):
        loop.update()
    initial = {path: pose(path) for path in [*CAMERAS.values(), "/OmniverseKit_Persp"]}
    for t, suffix in ((9.65, "_pick"), (15.6, ""), (22.8, "_place")):
        while loop.ctrl.elapsed < t:
            loop.update()
            display.refresh()
            assert not display.pick.failed
        timeline.pause()
        for _ in range(6):
            app.update()
        assert Gf.IsClose(pose("/OmniverseKit_Persp"), initial["/OmniverseKit_Persp"], 1e-6)
        for name, path in CAMERAS.items():
            assert Gf.IsClose(pose(path), initial[path], 1e-6) == (name == "Overhead"), name
        if not suffix:
            assert display.pick.both > 0
            for name in ("Wide", "Left wrist", "Right wrist", "Close up"):
                capture(name)
            select_view("Wide")
        capture("Overhead", suffix)
        if not display.pick.transferred:
            timeline.play()
            app.update()
    assert display.pick.transferred
    # Replay with the operator's overhead view selected.
    display.close()
    controller_type = type(loop.ctrl)
    loop.ctrl = loop.pick = None
    timeline.stop()
    for _ in range(5):
        app.update()
    timeline.play()
    for _ in range(5):
        app.update()
    loop.ctrl = controller_type()
    display = HandoffDisplay(loop.ctrl)
    loop.pick = display.pick
    for _ in range(8):
        loop.update()
        display.refresh()
    assert str(viewport.camera_path) == CAMERAS["Overhead"]
    assert Gf.IsClose(pose(CAMERAS["Overhead"]), initial[CAMERAS["Overhead"]], 1e-6)
    display.close()
    print("CAMERAS_VERIFIED", flush=True)


if __name__ == "__main__":
    for filename in SCENES:
        scene = Usd.Stage.Open(str(ROOT / filename))
        add_cameras(scene)
        if not scene.GetRootLayer().Save():
            raise RuntimeError(f"Could not update {filename}")
        print(filename, *CAMERAS.values())
