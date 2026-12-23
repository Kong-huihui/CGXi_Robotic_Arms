from pxr import Usd,UsdGeom,UsdShade
from collections import Counter
import numpy as np
s=Usd.Stage.Open("sim_ros2/preview/beam_camera_100/03.usda")
mats=set()
for p in s.Traverse():
 if not p.IsA(UsdGeom.Gprim) or UsdGeom.Imageable(p).ComputeVisibility()=='invisible':continue
 name=str(p.GetPath())
 m=UsdShade.MaterialBindingAPI(p).ComputeBoundMaterial()[0]
 if m and str(m.GetPath()) not in mats:
  mats.add(str(m.GetPath()))
  sh=m.ComputeSurfaceSource()[0]
  print(m.GetPath().name,sh.GetInput('diffuseColor').Get() if sh and sh.GetInput('diffuseColor') else '?')
 if not m or '/Stuffing/' in name:print(name,p.GetTypeName(),UsdGeom.Gprim(p).GetDisplayColorAttr().Get().__str__()[:45],UsdGeom.Imageable(p).ComputePurpose())
