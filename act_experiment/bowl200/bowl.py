"""A fixed open ceramic bowl. The same concave geometry is used for rendering and contact."""
import math
from pxr import Gf,Sdf,Usd,UsdGeom,UsdPhysics,UsdShade,Vt
from task import GOAL,TABLE,FLOOR,RIM,INNER
PATH="/World/GoalBowl"
def create(s):
    if s.GetPrimAtPath(PATH): return
    bowl=UsdGeom.Xform.Define(s,PATH)
    bowl.AddTranslateOp().Set(Gf.Vec3d(*GOAL,TABLE))
    # Outside surface runs upwards; the inside runs back down to the flat inner floor.
    profile=[(.091,0),(.103,.001),(.111,.005),(.120,.014),(.130,.030),(.138,.051),
             (.142,.069),(.141,.072),(.139,RIM),(.136,RIM),(.135,.070),(.131,.052),
             (.123,.032),(.113,.017),(.105,.011),(.097,FLOOR)]
    n=80
    points=[Gf.Vec3f(r*math.cos(i*math.tau/n),r*math.sin(i*math.tau/n),z) for r,z in profile for i in range(n)]
    faces=[]
    for row in range(len(profile)-1):
        for i in range(n):
            a=row*n+i
            b=row*n+(i+1)%n
            faces.extend((a,b,b+n,a,b+n,a+n))
    j=(len(profile)-1)*n
    for i in range(1,n-1):
        faces.extend((0,i+1,i,j,j+i,j+i+1))
    mesh=UsdGeom.Mesh.Define(s,PATH+"/Ceramic")
    verts=Vt.Vec3fArray(points)
    mesh.CreatePointsAttr(verts)
    mesh.CreateFaceVertexCountsAttr([3]*(len(faces)//3))
    mesh.CreateFaceVertexIndicesAttr(faces)
    mesh.CreateSubdivisionSchemeAttr("none")
    mesh.CreateExtentAttr(UsdGeom.Mesh.ComputeExtent(verts))
    color=Gf.Vec3f(.035,.30,.57)
    mesh.CreateDisplayColorAttr([color])
    mat=UsdShade.Material.Define(s,PATH+"/Glaze")
    shader=UsdShade.Shader.Define(s,PATH+"/Glaze/Surface")
    shader.CreateIdAttr("UsdPreviewSurface")
    shader.CreateInput("diffuseColor",Sdf.ValueTypeNames.Color3f).Set(color)
    shader.CreateInput("roughness",Sdf.ValueTypeNames.Float).Set(.32)
    shader.CreateOutput("surface",Sdf.ValueTypeNames.Token)
    mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(),"surface")
    pm=UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
    pm.CreateStaticFrictionAttr(.65)
    pm.CreateDynamicFrictionAttr(.55)
    pm.CreateRestitutionAttr(0.)
    prim=mesh.GetPrim()
    binder=UsdShade.MaterialBindingAPI.Apply(prim)
    binder.Bind(mat)
    binder.Bind(mat,materialPurpose="physics")
    UsdPhysics.CollisionAPI.Apply(prim)
    UsdPhysics.MeshCollisionAPI.Apply(prim).CreateApproximationAttr("none")
    prim.AddAppliedSchema("PhysxCollisionAPI")
    prim.CreateAttribute("physxCollision:contactOffset",Sdf.ValueTypeNames.Float).Set(.0007)
    prim.CreateAttribute("physxCollision:restOffset",Sdf.ValueTypeNames.Float).Set(0.)
