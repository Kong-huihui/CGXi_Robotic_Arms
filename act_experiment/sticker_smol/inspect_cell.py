from pxr import Usd,UsdGeom
from clearance import right_models
from g6_clearance import *
import json
from pathlib import Path
rt=Path(__file__).resolve().parents[2]
stage=Usd.Stage.Open(str(rt/'act_experiment/sticker200/results/CGXi_Sticker.usda'))
r=json.loads((rt/'calibration/poses/P6.json').read_text())
w=right_models(stage,r['dh'])[0]
q=np.array([[0,0,0,0,0,0,.078]])
f=w.forward(w.angles(q))[0]
for j in (7,9,11):
 print(j,(np.linalg.inv(f[6])@f[j]).round(5))
for p in ('','/root_joint','/G6_base','/joints/G6_joint1','/joints/LB80_ForceTorqueJoint','/AG105_LeftPad'):
 prim=stage.GetPrimAtPath('/World/RightArm'+p)
 print(p,'attrs',[(str(a.GetName()),str(a.Get())[:90]) for a in prim.GetAttributes() if a.HasAuthoredValueOpinion() and ('xformOp' in a.GetName() or 'local' in a.GetName() or 'targetPosition' in a.GetName() or 'state:' in a.GetName())])
 if p=='/AG105_LeftPad':print([c.GetName() for c in prim.GetChildren()])
print('pose',np.array(r['q_deg']))
print('p6',w.forward(w.angles(np.array([[*r['q_deg'],.078]])))[0][6])
for j in ('G6_joint1','G6_joint2','G6_joint3','G6_joint4','G6_joint5','G6_joint6'):
 p=stage.GetPrimAtPath('/World/RightArm/joints/'+j)
 print(j,[p.GetAttribute(k).Get() for k in ('physics:lowerLimit','physics:upperLimit')])
for j in ('PadContact','FingerCollision'):
 p=stage.GetPrimAtPath('/World/RightArm/AG105_LeftPad/'+j)
 print(j,UsdGeom.BBoxCache(0,['default','render','guide']).ComputeLocalBound(p).ComputeAlignedRange())
print('fixed',stage.GetPrimAtPath('/World/RightArm/root_joint').GetRelationship('physics:body1').GetTargets())
print('left',Workcell(stage).pre[0,0])
from scipy.optimize import least_squares
for x,y,z in [(.1,-.272,.52),(-.045,-.272,.31),(.205,-.272,.31),(-.14,-.272,.53)]:
 seed=[50.,-45.,100.,-45.,35.,-90.]
 def residual(v):
    a=w.forward(w.angles(np.array([[*v,.08]])))[0,6]
    return np.r_[a[:3,3]-[x,y,z+.8],.25*Rotation.from_matrix(a[:3,:3]@np.array([[0,1,0],[1,0,0],[0,0,-1]])).as_rotvec()]
 res=least_squares(residual,seed)
 pt=np.array([[*np.zeros(6),.145],[*res.x,.08]])
 guard=Workcell(stage)
 guard.pre[1]=w.pre[0]
 guard.post[1]=w.post[0]
 guard.radii=guard._radii()
 print(x,y,z,res.x.round(2),res.cost)
 try:guard.segment(pt,pt)
 except Exception as e:print(e)
from plan import TARGET,park
stage2=Usd.Stage.Open(str(TARGET))
w2=Workcell(stage2)
for a0,a1 in [('pre',0),('post',0),('centres',0),('half',0)]:
 print('diff',a0,abs(getattr(w2,a0)[1]-getattr(w,a0)[0]).max())
print('right',w2.pre[1,0])
for r in [w,w2]:
 pt=np.array([[*park(w),.145]])
 if r is w2:pt=np.vstack(([0]*6+[.145],pt))
 print('FK',r.forward(r.angles(pt))[-1,6])
 try:r.segment(pt,pt)
 except Exception as e:print(e)
for l,m,n in zip(w.labels,w.half[0],w2.half[1]):
 if max(abs(n-m))>.001:print(l,m.round(3),n.round(3))
from pxr import Kind
for t in BODIES:Usd.ModelAPI(stage2.GetPrimAtPath('/World/RightArm/'+t)).SetKind(Kind.Tokens.component)
w3=Workcell(stage2)
print('diff component',abs(w3.half[1]-w.half[0]).max())
