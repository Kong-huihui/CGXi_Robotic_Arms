"""Plush local axes: X from crown to feet, Y across the belly, Z towards face."""
import os
from dataclasses import dataclass
import numpy as np
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation
from pxr import Gf, Sdf, UsdGeom, UsdPhysics, UsdShade, Vt
from plush import LINKS, FILL
from yellow_toy import TOY
from sim_ros2.plush_surface import create

# Approximate dimensions from six photographs. The support height includes
# the tail and crest and differs from the head radius. No settled pose assumed.
THICKNESS = .102
TORSO_DEPTH = .091
SUPPORT = .068
START = np.array([.100, -.390])
SHIFT = np.array([.300, 0.])
BELLY = .094
HEAD = .110
# Metal fingertip midpoint, toward the crown from the model origin.
OFFSET = -.013
GRASP_Z = .016
GRASP_GAP = .088
# Approximate the soft crest and tail folded against the back on the table.
# Physics keeps the support profile. The visible fabric recovers when lifted.
REST_HEIGHT = .047
# Positive roll turns the face toward the front edge (-Y).
REST_ROTATION = Rotation.from_euler("x", 12., degrees=True)
# Per side, SI units. Two opposing springs act in series across the width.
BELLY_TRAVEL = .015
BELLY_K = 500.
RECOVERY_S = .05
RELAXATION_S = .32
TRANSIENT = .20


@dataclass(frozen=True)
class HeadProfile:
    travel: float
    stiffness: float
    reference: float
    patch_radius: float = 0.
    min_patch_radius: float = 0.
    pad_half_length: float = 0.


ORIGINAL = HeadProfile(.014, 650., .009)
# The 58.86 mm encoder width constrains travel, not force. Scale the
# nonlinear spring so that k * reference stays near the original 5.85 N.
# Contact radii are hypotheses bounded by the 20 x 33 mm pad.
FACE_UP = HeadProfile(.028, 245., .024, .010, .0096, .0165)
PROFILE = FACE_UP if os.getenv("CGXI_MEASURED_PICK") == "1" else ORIGINAL
HEAD_TRAVEL = PROFILE.travel
HEAD_K = PROFILE.stiffness
REFERENCE = np.array([PROFILE.reference]*2 + [.009]*2)


class Filling:
    """Nonlinear elastic spring plus one relaxing branch at each contact face."""
    def __init__(self, obj):
        self.obj = obj
        self.memory = np.zeros(4)
        self.targets = obj.body.get_dof_position_targets().copy()
        self.ids = np.array([0], dtype=np.uint32)

    def step(self, dt):
        # Use only the measured joint displacement. No dependence on arm
        # commands, trajectory phase, or an assumed grasp.
        q = self.obj.body.get_dof_positions()[0, self.obj.indices].astype(float)
        if not np.isfinite(q).all():
            raise ValueError("Invalid stuffing displacement")
        self.memory += -np.expm1(-dt / RELAXATION_S) * (q - self.memory)
        # The implicit PhysX drive already supplies -K*q - C*qdot.
        # Shift its equilibrium for the cubic and Maxwell contributions.
        restoring = q * (.75 + .25 * (q/REFERENCE)**2) + TRANSIENT * (q-self.memory)
        self.targets[0, self.obj.indices] = q - restoring
        self.obj.body.set_dof_position_targets(self.targets, self.ids)


def flatten_back(points, scale):
    """Limit local back depth at the tilted support plane. Preserve local Y."""
    _, s, c = REST_ROTATION.as_matrix()[2]
    floor = (-REST_HEIGHT * scale - s * points[:, 1]) / c
    points[:, 2] = np.maximum(points[:, 2], floor)


def hull(stage, path, points, material):
    """Sample extreme vertices and build a closed, convex PhysX proxy."""
    t = np.arange(128)
    a, z = t*2.39996323, 1-(2*t+1)/len(t)
    r = np.sqrt(1-z*z)
    axes = np.vstack([np.stack([np.cos(a)*r,np.sin(a)*r,z],1),np.eye(3),-np.eye(3)])
    ids = np.unique(np.argmax(points@axes.T,axis=0))
    pts = points[ids]
    poly = ConvexHull(pts)
    tri = poly.simplices.copy()
    u,v,w = pts[tri].transpose(1,0,2)
    inward = (np.cross(v-u,w-u)*poly.equations[:,:3]).sum(1)<0
    tri[inward] = tri[inward,::-1]
    obj = UsdGeom.Mesh.Define(stage,path)
    obj.CreatePurposeAttr("guide")
    obj.CreateSubdivisionSchemeAttr("none")
    vertices = Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(pts*.001,np.float32))
    obj.CreatePointsAttr(vertices)
    obj.CreateExtentAttr(UsdGeom.Mesh.ComputeExtent(vertices))
    obj.CreateFaceVertexCountsAttr([3]*len(tri))
    obj.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(tri.ravel().astype(np.int32)))
    prim = obj.GetPrim()
    UsdPhysics.CollisionAPI.Apply(prim)
    UsdPhysics.MeshCollisionAPI.Apply(prim).CreateApproximationAttr("convexHull")
    UsdShade.MaterialBindingAPI.Apply(prim).Bind(material,materialPurpose="physics")
    prim.AddAppliedSchema("PhysxCollisionAPI")
    prim.CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float).Set(.0007)
    prim.CreateAttribute("physxCollision:restOffset", Sdf.ValueTypeNames.Float).Set(0.)


def build(stage, table, *, resting=False, start=START):
    body = stage.GetPrimAtPath(TOY)
    body.CreateAttribute("physxArticulation:sleepThreshold", Sdf.ValueTypeNames.Float).Set(0.)
    for p in list(body.GetChildren()):
        if p.GetName() != "Looks":
            p.SetActive(False)
    origin = np.r_[start,table+(REST_HEIGHT if resting else SUPPORT)+.0004]
    body.GetAttribute("xformOp:translate").Set(Gf.Vec3d(*origin))
    rotation = REST_ROTATION if resting else Rotation.identity()
    x, y, z, w = rotation.as_quat()
    orient = Gf.Quatf(float(w), float(x), float(y), float(z))
    if resting:
        UsdGeom.Xformable(body).AddOrientOp().Set(orient)
    mass = UsdPhysics.MassAPI(body)
    mass.GetCenterOfMassAttr().Set(Gf.Vec3f(-.004,0.,0.))
    mass.GetDiagonalInertiaAttr().Set(Gf.Vec3f(.000111,.000214,.000214))
    shapes = create(stage)
    if resting:
        for pts in shapes.values():
            flatten_back(pts, 1000.)
        for prim in body.GetChildren():
            if prim.IsA(UsdGeom.Mesh):
                mesh = UsdGeom.Mesh(prim)
                pts = np.array(mesh.GetPointsAttr().Get())
                if np.min(pts @ REST_ROTATION.as_matrix()[2]) < -REST_HEIGHT:
                    # Retain uncompressed heights only in the session layer.
                    prim.CreateAttribute("plush:freeZ", Sdf.ValueTypeNames.FloatArray).Set(
                        Vt.FloatArray.FromNumpy(np.ascontiguousarray(pts[:, 2])))
                    flatten_back(pts, 1.)
                    vertices = Vt.Vec3fArray.FromNumpy(pts)
                    mesh.GetPointsAttr().Set(vertices)
    material = UsdShade.Material.Get(stage,TOY+"/Looks/Grip")
    for name, pts in shapes.items():
        if name not in ("Head","Body"):
            hull(stage,TOY+"/Flat"+name+"Hull",pts,material)

    # Split the head and belly along Y. Only the side caps ride the four
    # original spring joints. Local vertices are relative to the link origin.
    for k,path in enumerate(LINKS):
        head = k < 2
        name = path.split("/")[-1]
        sign = 2*(k%2)-1
        width, travel, x = (HEAD,HEAD_TRAVEL,-.037) if head else (BELLY,BELLY_TRAVEL,.043)
        pts = shapes["Head" if head else "Body"]
        cut = (width/2-travel)*1000
        if sign < 0:
            core = pts.copy()
            core[:,1] = np.clip(core[:,1],-cut,cut)
            hull(stage,TOY+"/Flat"+name[:-5]+"Core",core,material)
        face = pts[sign*pts[:,1]>=cut-.5]
        if head and PROFILE.pad_half_length:
            # Approximate flattening of the outer pile over a 33 mm pad.
            # Sagitta of a 55 mm radius section across half its length.
            limit = np.sqrt((width*500)**2-(PROFILE.pad_half_length*1000)**2)
            face[:,1] = sign*np.minimum(sign*face[:,1],limit)
        pos = np.array([x, sign*(width-travel)/2, 0.])
        link = stage.GetPrimAtPath(path)
        link.GetAttribute("xformOp:translate").Set(Gf.Vec3d(*(origin + rotation.apply(pos))))
        if resting:
            UsdGeom.Xformable(link).AddOrientOp().Set(orient)
        props = UsdPhysics.MassAPI(link)
        size = np.ptp(face,axis=0)*.001
        inertia = props.GetMassAttr().Get()/12*((size**2).sum()-size**2)
        props.GetDiagonalInertiaAttr().Set(Gf.Vec3f(*inertia.tolist()))
        stage.GetPrimAtPath(path+"/Face").SetActive(False)
        hull(stage,path+"/SoftFace",face-pos*1000,material)
        if head and PROFILE.patch_radius:
            # Scenario only: finite contact area of a compressed fabric patch.
            from pxr import PhysxSchema
            face_api = PhysxSchema.PhysxCollisionAPI(stage.GetPrimAtPath(path+"/SoftFace"))
            face_api.CreateTorsionalPatchRadiusAttr(PROFILE.patch_radius)
            face_api.CreateMinTorsionalPatchRadiusAttr(PROFILE.min_patch_radius)
        joint = UsdPhysics.PrismaticJoint.Get(stage,FILL+"/Spring"+name)
        joint.GetAxisAttr().Set("Y")
        joint.GetLocalPos0Attr().Set(Gf.Vec3f(*pos.tolist()))
        joint.GetLowerLimitAttr().Set(-travel if sign > 0 else -.0002)
        joint.GetUpperLimitAttr().Set(travel if sign < 0 else .0002)
        k_s = HEAD_K if head else BELLY_K
        spring = UsdPhysics.DriveAPI(joint.GetPrim(), "linear")
        spring.GetStiffnessAttr().Set(k_s)
        spring.GetDampingAttr().Set(k_s * RECOVERY_S)


class Cover:
    """Map measured compression and clearance to the fabric and short pile."""
    def __init__(self, stage, obj, table, render_dt):
        self.obj = obj
        self.table = table
        self.recovery = -np.expm1(-render_dt / RECOVERY_S)
        self.free = 0.
        self.parts = []
        for prim in stage.GetPrimAtPath(TOY).GetChildren():
            name = prim.GetName()
            head = name in ("FlatHead", "FlatPileHeadHoney")
            if PROFILE is FACE_UP and name.startswith(("FlatWhite", "FlatRim", "FlatEye",
                                                       "FlatGlint", "FlatTear", "FlatBrow")):
                # Keep the embroidery attached when the wider elastic layer moves.
                head = True
            belly = name in ("FlatBody", "FlatPileBodyHoney")
            free_z = prim.GetAttribute("plush:freeZ")
            if not (free_z or head or belly):
                continue
            mesh = UsdGeom.Mesh(prim)
            rest = np.array(mesh.GetPointsAttr().Get())
            normals = np.array(mesh.GetNormalsAttr().Get())
            dz = np.asarray(free_z.Get()) - rest[:, 2] if free_z else None
            side = 0 if head else 2 if belly else None
            width, travel = (HEAD, HEAD_TRAVEL) if head else (BELLY, BELLY_TRAVEL)
            weight = np.clip((abs(rest[:, 1]) - (width/2 - travel)) / travel, 0., 1.)
            self.parts.append((mesh, rest, normals, dz, side, weight, travel))
        self.last = np.zeros(4)
        self.last_free = 0.

    def update(self, delta):
        pose = self.obj.body.get_root_transforms()[0]
        height = float(pose[2]) - self.table
        up = Rotation.from_quat(pose[3:]).as_matrix()[2]
        # Recover on unloading and compress without delay on landing.
        available = np.clip((height - REST_HEIGHT) / (SUPPORT - REST_HEIGHT), 0., 1.)
        self.free = min(available, self.free + self.recovery * (available - self.free))
        back_changed = abs(self.free-self.last_free) > .001
        compression = np.maximum(delta, 0.)
        changed = (abs(compression-self.last).reshape(2, 2).max(axis=1) > .000025)
        for mesh, rest, normals, dz, side, weight, travel in self.parts:
            if not ((dz is not None and back_changed) or (side is not None and changed[side//2])):
                continue
            pts = rest.copy()
            n = normals.copy()
            if side is not None:
                displacement = np.where(rest[:, 1] < 0, compression[side], -compression[side+1])
                pts[:,1] += weight * displacement
                # Inverse transpose of the strain in the layer that moves.
                active = (weight > 0) & (weight < 1)
                n[active, 1] /= np.maximum(.01, 1 - np.abs(displacement[active]) / travel)
            if dz is not None:
                pts[:, 2] += dz * self.free
                # Transition the flattened underside's normal back to the
                # free surface as the crest and tail unload.
                blend = np.minimum(1., -dz / .003) * (1. - self.free)
                n -= blend[:, None] * (n + up)
                if up[2] > .5 and height < SUPPORT + .005:
                    floor = (-height - pts[:, :2] @ up[:2]) / up[2]
                    pts[:, 2] = np.maximum(pts[:, 2], floor)
            n /= np.maximum(1.e-10, np.linalg.norm(n, axis=1, keepdims=True))
            mesh.GetPointsAttr().Set(Vt.Vec3fArray.FromNumpy(pts))
            mesh.GetNormalsAttr().Set(Vt.Vec3fArray.FromNumpy(n))
        if back_changed:
            self.last_free = self.free
        self.last[changed.repeat(2)] = compression[changed.repeat(2)]
