"""A thin, matte, purely visual marker. The existing worktop provides the physical surface."""
from pxr import Gf, UsdGeom, UsdShade, Sdf
from task import GOAL, TABLE, TARGET_RADIUS

PATH="/World/BlueSticker"
WORKTOP="/World/ProfileFrame/Worktop"
def create(stage):
    mark=UsdGeom.Cylinder.Define(stage,PATH)
    mark.CreateAxisAttr(UsdGeom.Tokens.z)
    mark.CreateRadiusAttr(TARGET_RADIUS)
    mark.CreateHeightAttr(.0002)
    mark.AddTranslateOp().Set(Gf.Vec3d(*GOAL,TABLE+.00012))
    color=Gf.Vec3f(.006,.115,.82)
    mark.CreateDisplayColorAttr([color])
    mat=UsdShade.Material.Define(stage,PATH+"/Blue")
    shader=UsdShade.Shader.Define(stage,PATH+"/Blue/Surface")
    shader.CreateIdAttr("UsdPreviewSurface")
    shader.CreateInput("diffuseColor",Sdf.ValueTypeNames.Color3f).Set(color)
    shader.CreateInput("roughness",Sdf.ValueTypeNames.Float).Set(.78)
    shader.CreateOutput("surface",Sdf.ValueTypeNames.Token)
    mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(),"surface")
    UsdShade.MaterialBindingAPI.Apply(mark.GetPrim()).Bind(mat)
