from pxr import Usd,UsdGeom,UsdShade
from collections import Counter
import numpy as np
s=Usd.Stage.Open("sim_ros2/preview/beam_camera_100/03.usda")
from collections import Counter
c=UsdGeom.XformCache()
for p in s.Traverse():
 if p.IsA(UsdGeom.Gprim) and UsdGeom.Imageable(p).ComputeVisibility()!='invisible' and UsdGeom.Imageable(p).ComputePurpose()!='guide':
  if p.GetTypeName()!='Mesh':print(p.GetPath(),p.GetTypeName())
  elif str(p.GetPath()).endswith(('link4/mesh','FlatHead','Housing','FlatPileHeadHoney','Head/FrontGlass')):
   m=UsdGeom.Mesh(p)
   print(p.GetPath(),len(m.GetPointsAttr().Get()),len(m.GetNormalsAttr().Get() or []),m.GetNormalsInterpolation(),np.array(m.GetPointsAttr().Get()).ptp(0) if False else np.ptp(np.array(m.GetPointsAttr().Get()),axis=0),[(a.GetName(),str(UsdShade.MaterialBindingAPI(a).ComputeBoundMaterial()[0].GetPath()),len(UsdGeom.Subset(a).GetIndicesAttr().Get())) for a in p.GetChildren() if a.IsA(UsdGeom.Subset)])
   if str(p.GetPath()).endswith('FlatHead'):print(np.array(c.GetLocalToWorldTransform(p)),np.array(c.GetLocalToWorldTransform(p.GetParent())))
