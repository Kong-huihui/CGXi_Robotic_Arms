"""Contact-driven, local compliance for the two grasp regions of the stuffed toy.

Generate the overlay with python plush.py (requires usd-core).
"""
from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, Vt

from yellow_toy import ASSET, TOY

ASSET_PLUSH = Path(__file__).with_name("CGXi_YellowToy_Plush.usda")
FILL = "/World/Stuffing"
# Axis, stiffness (N/m), damping (N s/m), travel (m), mass (kg) per side.
# Each side moves independently. These starting values are not material measurements.
REGIONS = {"Head": ("X", 5500., 65., .007, .004),
           "Belly": ("Y", 2700., 40., .013, .006)}
SIDES = ("Minus", "Plus")
LINKS = [f"{FILL}/{region}{side}" for region in REGIONS for side in SIDES]
CLOSED_GAPS = (.034, .068)


def build():
    stage = Usd.Stage.CreateInMemory()
    stage.GetRootLayer().subLayerPaths = [str(ASSET)]
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.)
    body = stage.GetPrimAtPath(TOY)
    origin = body.GetAttribute("xformOp:translate").Get()
    UsdPhysics.ArticulationRootAPI.Apply(body)
    body.AddAppliedSchema("PhysxArticulationAPI")
    body.CreateAttribute("physxArticulation:enabledSelfCollisions", Sdf.ValueTypeNames.Bool).Set(False)
    body.CreateAttribute("physxArticulation:solverPositionIterationCount", Sdf.ValueTypeNames.Int).Set(64)
    body.CreateAttribute("physxArticulation:solverVelocityIterationCount", Sdf.ValueTypeNames.Int).Set(1)
    core = UsdPhysics.MassAPI(body)
    total = core.GetMassAttr().Get()
    center = np.array(core.GetCenterOfMassAttr().Get(), dtype=float)
    inertia = np.array(core.GetDiagonalInertiaAttr().Get(), dtype=float)
    moment = total*center
    UsdGeom.Scope.Define(stage, FILL)
    material = UsdShade.Material.Get(stage, TOY + "/Looks/Grip")
    for region, (axis, k, damping, travel, mass) in REGIONS.items():
        hull = stage.GetPrimAtPath(TOY + "/" + region + "Hull")
        base = np.array(hull.GetAttribute("xformOp:translate").Get())
        size = np.array(hull.GetAttribute("xformOp:scale").Get(), dtype=float)
        dim = "XYZ".index(axis)
        half = size[dim]/2
        size[dim] = travel + .001
        # Leave a central core. Only the two floating faces contact the jaws.
        dims = np.array(size)
        dims[dim] = 2*(half-travel)
        hull.GetAttribute("xformOp:scale").Set(Gf.Vec3d(*dims))
        for side, sign in zip(SIDES, (-1, 1)):
            name = region + side
            link = FILL + "/" + name
            pos = base.copy()
            pos[dim] += sign * (half-size[dim]/2)
            obj = UsdGeom.Xform.Define(stage, link)
            obj.AddTranslateOp().Set(origin + Gf.Vec3d(*pos))
            prim = obj.GetPrim()
            UsdPhysics.RigidBodyAPI.Apply(prim)
            m = UsdPhysics.MassAPI.Apply(prim)
            m.CreateMassAttr(mass)
            diagonal = mass/12 * ((size**2).sum()-size**2)
            m.CreateDiagonalInertiaAttr(Gf.Vec3f(*diagonal))
            m.CreateCenterOfMassAttr(Gf.Vec3f(0))
            m.CreatePrincipalAxesAttr(Gf.Quatf(1))
            total -= mass
            moment -= mass*pos
            arm2 = (pos-center)**2
            inertia -= diagonal + mass*(arm2.sum()-arm2)
            prim.AddAppliedSchema("PhysxContactReportAPI")
            prim.CreateAttribute("physxContactReport:threshold", Sdf.ValueTypeNames.Float).Set(0.)
            shape = UsdGeom.Cube.Define(stage, link+"/Face")
            shape.CreateSizeAttr(1.)
            shape.CreatePurposeAttr("guide")
            shape.CreateExtentAttr([Gf.Vec3f(-.5), Gf.Vec3f(.5)])
            shape.AddScaleOp().Set(Gf.Vec3d(*size))
            face = shape.GetPrim()
            UsdPhysics.CollisionAPI.Apply(face)
            UsdShade.MaterialBindingAPI.Apply(face).Bind(material, materialPurpose="physics")
            face.AddAppliedSchema("PhysxCollisionAPI")
            face.CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float).Set(.0007)
            face.CreateAttribute("physxCollision:restOffset", Sdf.ValueTypeNames.Float).Set(0.)
            joint = UsdPhysics.PrismaticJoint.Define(stage, FILL + "/Spring" + name)
            joint.CreateBody0Rel().SetTargets([TOY])
            joint.CreateBody1Rel().SetTargets([link])
            joint.CreateAxisAttr(axis)
            joint.CreateLocalPos0Attr(Gf.Vec3f(*pos))
            joint.CreateLocalPos1Attr(Gf.Vec3f(0))
            joint.CreateLowerLimitAttr(-travel if sign > 0 else -.0002)
            joint.CreateUpperLimitAttr(travel if sign < 0 else .0002)
            spring = UsdPhysics.DriveAPI.Apply(joint.GetPrim(), "linear")
            spring.CreateTypeAttr("force")
            spring.CreateTargetPositionAttr(0.)
            spring.CreateTargetVelocityAttr(0.)
            spring.CreateStiffnessAttr(k)
            spring.CreateDampingAttr(damping)
    # Split the original 95 g and preserve its rest centre and diagonal inertia.
    delta2 = (moment/total-center)**2
    core.GetMassAttr().Set(total)
    core.GetCenterOfMassAttr().Set(Gf.Vec3f(*(moment/total)))
    core.GetDiagonalInertiaAttr().Set(Gf.Vec3f(*(inertia-total*(delta2.sum()-delta2))))
    layer = stage.GetRootLayer()
    layer.subLayerPaths = ["./"+ASSET.name]
    if not layer.Export(str(ASSET_PLUSH)):
        raise RuntimeError("Failed to export plush overlay")


def _weights(points):
    """Local blend weights per side. The cover is attached to the moving faces."""
    x, y, z = points.T

    def smooth(t):
        t = np.clip(t, 0., 1.)
        return t*t*(3.-2.*t)

    head = smooth((z-.112)/.024)*smooth((.182-z)/.021)
    belly = smooth((z-.052)/.023)*smooth((.124-z)/.024)
    return np.stack([head*np.clip(-x/.021, 0., 1.), -head*np.clip(x/.021, 0., 1.),
                     belly*np.clip(-y/.043, 0., 1.), -belly*np.clip(y/.043, 0., 1.)])


class PlushSkin:
    """Map measured spring positions to the cover; no commands or animation clocks."""

    def __init__(self, stage):
        self.stage = stage
        self.last = np.zeros(4)
        self.meshes = []
        self.details = []
        for prim in stage.GetPrimAtPath(TOY).GetChildren():
            if prim.IsA(UsdGeom.Sphere):
                attr = prim.GetAttribute("xformOp:translate")
                center = np.array(attr.Get())
                weights = _weights(center[None, :])[:, 0]
                if weights.any():
                    self.details.append((attr, center, weights))
            elif prim.IsA(UsdGeom.Mesh):
                mesh = UsdGeom.Mesh(prim)
                rest = np.array(mesh.GetPointsAttr().Get())
                weights = _weights(rest)
                if not weights.any():
                    continue
                normals = np.array(mesh.GetNormalsAttr().Get())
                # Precompute first-order normal corrections for the local strain.
                gradients = np.stack([(_weights(rest+d)-_weights(rest-d))/.0001
                                      for d in np.eye(3, dtype=np.float32)*.00005], axis=-1)
                for i in range(4):
                    gradients[i] *= normals[:, i//2, None]
                self.meshes.append((mesh, rest, normals, weights, gradients))

    def update(self, displacement):
        delta = np.maximum(displacement, 0.).astype(np.float32)
        if delta.max() < .000025:
            delta.fill(0.)
        if np.max(np.abs(delta-self.last)) < .000025 and (delta.any() or not self.last.any()):
            return
        self.last = delta
        # The original scene and the authored rest pose remain untouched during replay.
        with Usd.EditContext(self.stage, self.stage.GetSessionLayer()), Sdf.ChangeBlock():
            for mesh, rest, normals, weights, gradients in self.meshes:
                points = rest.copy()
                points[:, 0] += delta[0]*weights[0] + delta[1]*weights[1]
                points[:, 1] += delta[2]*weights[2] + delta[3]*weights[3]
                n = normals - np.einsum("i,ijk->jk", delta, gradients)
                n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1.e-8)
                mesh.GetPointsAttr().Set(Vt.Vec3fArray.FromNumpy(points))
                mesh.GetNormalsAttr().Set(Vt.Vec3fArray.FromNumpy(n))
            for attr, center, weights in self.details:
                offset = (delta*weights).reshape(2, 2).sum(axis=1)
                attr.Set(Gf.Vec3d(*(center+[offset[0], offset[1], 0.])))


if __name__ == "__main__":
    build()
