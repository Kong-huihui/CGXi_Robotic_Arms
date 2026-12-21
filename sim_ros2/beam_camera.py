"""Visual-only fixed D455 and idle left arm for the single-arm flat workcell."""
from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade

from workcell_cameras import CAMERAS, MOUNTS

BEAM = "/World/ProfileFrame/UpperFrame/RearTie"
MOUNT = BEAM + "/PrintedMount"
HEAD = MOUNT + "/Head"
CAMERA = HEAD + "/BeamCamera"
BACKGROUND = "/World/Background/LeftArm"
SOURCE = Path(__file__).resolve().parents[1] / "CGXi_YellowToy_Handoff.usd"
PITCH = 34.0  # degrees below horizontal, looking from the rear toward the front


def align_mounts(stage):
    """Match the calibrated right mating face without changing its pose."""
    frame = "/World/ProfileFrame/"
    cache = UsdGeom.XformCache()

    def height(path):
        return cache.GetLocalToWorldTransform(stage.GetPrimAtPath(path)).ExtractTranslation()[2]

    z = height("/World/RightArm/G6_base")
    dz = z - height(frame+"RobotMounts/Left/FaceCenter")
    for path in (BACKGROUND, frame+"RobotMounts/Left", frame+"UpperFrame/MountArmLeft",
                 frame+"UpperFrame/MountBraceLowerLeft", frame+"UpperFrame/MountBraceUpperLeft",
                 BEAM):
        attr = stage.GetPrimAtPath(path).GetAttribute("xformOp:translate")
        shift = z-height(BEAM) if path == BEAM else dz
        attr.Set(attr.Get()+Gf.Vec3d(0,0,shift))
    cache.Clear()
    for path in (BACKGROUND+"/G6_base",frame+"RobotMounts/Left/FaceCenter",
                 frame+"RobotMounts/Right/FaceCenter",BEAM):
        np.testing.assert_allclose(height(path),z,atol=1.e-8,rtol=0)


def background(stage, source):
    """Use the original fully extended left CAD in a non-articulated namespace."""
    UsdGeom.Xform.Define(stage, "/World/Background")
    layer = stage.GetEditTarget().GetLayer()
    if not Sdf.CopySpec(source, "/World/LeftArm", layer, BACKGROUND):
        raise RuntimeError("Cannot copy the left C6 CAD")
    root = stage.GetPrimAtPath(BACKGROUND)
    for prim in list(Usd.PrimRange(root))[::-1]:
        if prim.IsA(UsdPhysics.Joint) or prim.IsA(UsdGeom.Camera):
            stage.RemovePrim(prim.GetPath())
            continue
        # Retain material bindings and visible pad meshes, never a second
        # simulated articulation, drive, passive collider or camera sensor.
        apis = prim.GetAppliedSchemas()
        keep = [a for a in apis if not a.lower().startswith(("physics", "physx"))]
        if apis != keep:
            prim.SetMetadata("apiSchemas", Sdf.TokenListOp.CreateExplicit(keep))
        for prop in prim.GetAuthoredProperties():
            if prop.GetName().startswith(("physics:", "physx", "state:", "drive:")):
                prim.RemoveProperty(prop.GetName())
    root.SetDocumentation("Left C6 in its extended rest pose. Static visual geometry only.")


def printed_bracket(stage, pose):
    """Model the adapter in mm. The 80 mm rear extrusion faces forward at y=-40."""
    mat = UsdShade.Material.Define(stage, MOUNT+"/PETG")
    shader = UsdShade.Shader.Define(stage, MOUNT+"/PETG/Surface")
    shader.CreateIdAttr("UsdPreviewSurface")
    shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(.025, .24, .29))
    shader.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(.63)
    mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
    steel = UsdShade.Material.Get(stage, "/World/CameraMaterials/Steel")

    def block(path, center, size):
        box = UsdGeom.Cube.Define(stage, path)
        box.CreateSizeAttr(1.)
        box.CreateExtentAttr([(-.5,)*3, (.5,)*3])
        box.AddTranslateOp().Set(Gf.Vec3d(*(.001*np.array(center))))
        box.AddScaleOp().Set(Gf.Vec3f(*(.001*np.array(size))))
        UsdShade.MaterialBindingAPI.Apply(box.GetPrim()).Bind(mat)

    block(MOUNT+"/Backplate", (0,-44,0), (112,8,58))
    block(HEAD+"/Cradle", (0,0,29.1), (84,20,6))
    for side,sign in (("Left",-1),("Right",1)):
        # Two tapered printed webs from the backplate to the tilted cradle.
        a,b = [pose.Transform(Gf.Vec3d(0,y,.0321)) for y in (-.009,.009)]
        yz = [(-.048,-.020),(-.048,.024), tuple(b)[1:],tuple(a)[1:]]
        vertices = [(sign*.028+dx,y,z) for dx in (-.004,.004) for y,z in yz]
        web = UsdGeom.Mesh.Define(stage, MOUNT+"/Web"+side)
        web.CreatePointsAttr(vertices)
        web.CreateExtentAttr(UsdGeom.Mesh.ComputeExtent(web.GetPointsAttr().Get()))
        web.CreateFaceVertexCountsAttr([4]*6)
        web.CreateFaceVertexIndicesAttr([3,2,1,0, 4,5,6,7, 0,1,5,4, 1,2,6,5, 2,3,7,6, 3,0,4,7])
        web.CreateSubdivisionSchemeAttr("none")
        UsdShade.MaterialBindingAPI.Apply(web.GetPrim()).Bind(mat)
        for label,z in (("Upper",.020),("Lower",-.020)):
            bolt = UsdGeom.Cylinder.Define(stage, MOUNT+"/Bolt"+side+label)
            bolt.CreateAxisAttr("Y")
            bolt.CreateRadiusAttr(.005)
            bolt.CreateHeightAttr(.005)
            bolt.CreateExtentAttr([(-.005,-.0025,-.005),(.005,.0025,.005)])
            bolt.AddTranslateOp().Set(Gf.Vec3d(sign*.044,-.0505,z))
            UsdShade.MaterialBindingAPI.Apply(bolt.GetPrim()).Bind(steel)


def install(stage):
    """Author into the caller's session layer, preserving the calibrated right arm."""
    if stage.GetPrimAtPath("/World/LeftArm").IsActive():
        raise RuntimeError("The moving left arm must already be disabled")
    if stage.GetPrimAtPath(CAMERA):
        return
    source = Sdf.Layer.FindOrOpen(str(SOURCE))
    background(stage, source)
    align_mounts(stage)
    UsdGeom.Xform.Define(stage, MOUNT)
    pitch = np.deg2rad(PITCH)
    eye = Gf.Vec3d(0,-.109,0)
    fwd = Gf.Vec3d(0,-np.cos(pitch),-np.sin(pitch))
    pose = Gf.Matrix4d().SetLookAt(eye, eye+fwd, Gf.Vec3d(0,0,1)).GetInverse()
    UsdGeom.Xform.Define(stage, HEAD).AddTransformOp().Set(pose)
    printed_bracket(stage, pose)
    # The nominal CAD optical frame is distinct from the calibrated wrist
    # extrinsics. Express both D455 solids in their nominal optical frame.
    wrist = MOUNTS["Right wrist"]
    nominal = source.GetAttributeAtPath(wrist+"/Head.xformOp:transform").default
    for part in ("D455","FrontGlass"):
        dest = HEAD+"/"+part
        if not Sdf.CopySpec(source,wrist+"/"+part,stage.GetEditTarget().GetLayer(),dest):
            raise RuntimeError("Missing D455 part "+part)
        UsdGeom.Mesh.Get(stage,dest).AddTransformOp().Set(nominal.GetInverse())
    src = stage.GetPrimAtPath(CAMERAS["Right wrist"])
    camera = UsdGeom.Camera.Define(stage,CAMERA).GetPrim()
    for key in UsdGeom.Camera.GetSchemaAttributeNames(False):
        attr = src.GetAttribute(key)
        if attr and attr.HasAuthoredValueOpinion():
            camera.GetAttribute(key).Set(attr.Get())
    camera.SetDocumentation("Fixed RGB. Use sim_ros2.wrist_rgb.render_camera and Sensor for D455 distortion.")
