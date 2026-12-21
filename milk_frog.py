"""Create a self-contained dual G6 scene with an original mint and cream frog."""
from pathlib import Path
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade

ROOT = Path(__file__).resolve().parent
ASSET = ROOT / "CGXi_MilkFrog_IsaacSim.usd"
TOY = "/World/MilkFrog"
X, Y = -.0800225, -.265


def build():
    s = Usd.Stage.Open(str(ROOT / "CGXi_Dual_G6_IsaacSim.usd"))
    frog = UsdGeom.Xform.Define(s, TOY)
    frog.AddTranslateOp().Set(Gf.Vec3d(X, Y, .8005))
    p = frog.GetPrim()
    p.SetDocumentation("Mint milk frog plush. Rigid approximation with a broad, soft-looking head.")
    UsdPhysics.RigidBodyAPI.Apply(p)
    mass = UsdPhysics.MassAPI.Apply(p)
    mass.CreateMassAttr(.085)
    mass.CreateCenterOfMassAttr(Gf.Vec3f(0, 0, .060))
    mass.CreateDiagonalInertiaAttr(Gf.Vec3f(.000135, .00016, .000098))
    mass.CreatePrincipalAxesAttr(Gf.Quatf(1))
    p.AddAppliedSchema("PhysxContactReportAPI")
    p.CreateAttribute("physxContactReport:threshold", Sdf.ValueTypeNames.Float).Set(0.)
    p.AddAppliedSchema("PhysxRigidBodyAPI")
    p.CreateAttribute("physxRigidBody:solverPositionIterationCount", Sdf.ValueTypeNames.Int).Set(16)
    p.CreateAttribute("physxRigidBody:solverVelocityIterationCount", Sdf.ValueTypeNames.Int).Set(4)
    UsdGeom.Scope.Define(s, TOY + "/Looks")
    looks = {}
    for name, color in {
        "Mint": (.145, .65, .31), "Leaf": (.055, .395, .15),
        "Milk": (1., .895, .66), "Blush": (.99, .27, .245),
        "Cocoa": (.053, .023, .012), "Gleam": (1., .99, .93),
        "Sun": (.97, .50, .025), "Scarf": (.95, .145, .047),
    }.items():
        mat = UsdShade.Material.Define(s, TOY + "/Looks/" + name)
        sh = UsdShade.Shader.Define(s, mat.GetPath().AppendChild("Surface"))
        sh.CreateIdAttr("UsdPreviewSurface")
        sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color))
        sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(.32 if name == "Cocoa" else .89)
        sh.CreateOutput("surface", Sdf.ValueTypeNames.Token)
        mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), "surface")
        looks[name] = mat
    grip = UsdShade.Material.Define(s, TOY + "/Looks/Fabric")
    fm = UsdPhysics.MaterialAPI.Apply(grip.GetPrim())
    fm.CreateStaticFrictionAttr(1.0)
    fm.CreateDynamicFrictionAttr(.89)
    fm.CreateRestitutionAttr(0.)

    def ball(name, pos, radii, finish, tilt=0):
        b = UsdGeom.Sphere.Define(s, TOY + "/" + name)
        b.CreateRadiusAttr(1)
        b.AddTranslateOp().Set(Gf.Vec3d(*pos) * .001)
        if tilt:
            b.AddRotateYOp().Set(tilt)
        b.AddScaleOp().Set(Gf.Vec3f(*radii) * .001)
        UsdShade.MaterialBindingAPI.Apply(b.GetPrim()).Bind(looks[finish])

    ball("Body", (0, 0, 36), (39, 32, 36), "Mint")
    ball("Tummy", (0, -15, 34), (32, 21, 30), "Milk")
    ball("Bandana", (0, 0, 57), (38, 32, 8), "Scarf")
    ball("Button", (0, -31, 54), (6, 4, 6), "Sun")
    ball("Head", (0, 0, 82), (51, 40, 32), "Mint")
    ball("Muzzle", (0, -18, 74), (43, 24, 19), "Milk")
    for sign, side in ((-1, "L"), (1, "R")):
        ball(side+"Leg", (sign*31, 3, 20), (16, 23, 19), "Leaf")
        ball(side+"Foot", (sign*28, -16, 9), (17, 21, 9), "Mint")
        ball(side+"Arm", (sign*35, -18, 38), (10, 11, 17), "Mint", sign*23)
        ball(side+"Hand", (sign*29, -27, 28), (10, 9, 8), "Mint")
        for j in range(3):
            ball(f"{side}Toe{j}", (sign*(20+j*7), -33+(j-1)**2*2, 7), (5, 7, 5), "Mint")
        ball(side+"EyeBump", (sign*28, -6, 107), (18, 18, 19), "Mint")
        ball(side+"EyeWhite", (sign*28, -18, 108), (14, 11, 14), "Gleam")
        ball(side+"Eye", (sign*27, -27, 108), (9, 5, 10), "Cocoa")
        ball(side+"Spark", (sign*27-3, -31.6, 112), (2.8, 1.5, 2.8), "Gleam")
        ball(side+"Blush", (sign*31, -31, 80), (8, 2.7, 4.4), "Blush")
        ball(side+"Nostril", (sign*5, -40, 88), (1.5, 1, 1.6), "Leaf")
    for j in range(-9, 10):
        ball("Stitch%02d" % (j+9), (1.5*j, -41.8+.013*j*j, 72.5+.053*j*j),
             (1.34, 1.05, 1.25), "Cocoa")

    def collision(name, pos, dims):
        q = UsdGeom.Cube.Define(s, TOY + "/" + name)
        q.CreateSizeAttr(1)
        q.CreatePurposeAttr("guide")
        q.CreateExtentAttr([Gf.Vec3f(-.5), Gf.Vec3f(.5)])
        q.AddTranslateOp().Set(Gf.Vec3d(*pos)*.001)
        q.AddScaleOp().Set(Gf.Vec3f(*dims)*.001)
        UsdPhysics.CollisionAPI.Apply(q.GetPrim())
        UsdShade.MaterialBindingAPI.Apply(q.GetPrim()).Bind(grip, materialPurpose="physics")
        prim = q.GetPrim()
        prim.AddAppliedSchema("PhysxCollisionAPI")
        prim.CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float).Set(.001)
        prim.CreateAttribute("physxCollision:restOffset", Sdf.ValueTypeNames.Float).Set(0.)
    collision("BaseHull", (0, -2, 8), (84, 60, 16))
    collision("BodyHull", (0, 0, 37), (76, 60, 42))
    collision("HeadHull", (0, 0, 82), (100, 60, 48))
    collision("EyeHull", (0, -6, 116), (82, 30, 20))
    for side in ("Left", "Right"):
        for shape in ("PadContact", "FingerCollision"):
            p = s.GetPrimAtPath(f"/World/LeftArm/AG105_{side}Pad/{shape}")
            p.AddAppliedSchema("PhysxCollisionAPI")
            p.CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float).Set(.001)
            p.CreateAttribute("physxCollision:restOffset", Sdf.ValueTypeNames.Float).Set(0.)
    s.SetEndTimeCode(3600)
    assert s.GetRootLayer().Export(str(ASSET), args={"format": "usdc"})
    print(ASSET)


if __name__ == "__main__":
    build()
