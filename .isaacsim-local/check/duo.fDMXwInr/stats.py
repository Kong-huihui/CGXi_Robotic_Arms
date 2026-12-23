from pxr import Usd,UsdGeom,UsdShade
from collections import Counter
import numpy as np
s=Usd.Stage.Open("sim_ros2/preview/beam_camera_100/03.usda")
v=Counter();tri=Counter();n=Counter();face=Counter()
for p in s.Traverse():
 if not p.IsA(UsdGeom.Imageable) or UsdGeom.Imageable(p).ComputeVisibility()=='invisible':continue
 name=str(p.GetPath())
 tp=p.GetTypeName()
 v[tp]+=1
 if tp=='Camera':print(name)
 if tp=='Mesh':
  m=UsdGeom.Mesh(p)
  idx=len(m.GetFaceVertexIndicesAttr().Get())
  tri['/'.join(name.split('/')[:3])]+=idx
  n[name]=idx
  face.update(np.array(m.GetFaceVertexCountsAttr().Get()).tolist())
  if name.endswith('FlatHead') or np.random.rand()<.006:
   mat=UsdShade.MaterialBindingAPI(p).ComputeBoundMaterial()[0]
   print(name, m.GetDisplayColorAttr().Get().__str__()[:60],mat.GetPath() if mat else 'no material',m.GetNormalsInterpolation(),m.GetSubdivisionSchemeAttr().Get())
print(v,tri,face,n.most_common(10))
