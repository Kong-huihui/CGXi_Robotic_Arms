"""Build a simulation-only layer from the right C6 fit. Cartesian targets for the offline teacher only."""
from pathlib import Path
import os,json,sys
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation
from scipy.interpolate import CubicSpline
from pxr import Usd,UsdGeom,Gf,UsdPhysics,Kind
from g6_clearance import BODIES,JOINTS,Workcell,ClearanceError
from clearance import right_models
from compare import world,rotate
ROOT=Path(__file__).resolve().parent
TOP=ROOT.parents[1]
CAL=TOP/'calibration'
SCENE=TOP/'act_experiment/sticker200/results/CGXi_Sticker.usda'
TARGET=ROOT/'run/CGXi_single_right.usda'
ARM='/World/RightArm'
GOAL=np.array([.205,-.272])
START=GOAL-[.25,0.]
DH=json.loads((CAL/'poses/P6.json').read_text())['dh']
assert DH==json.loads((CAL/'c6_ros2/validation/read.json').read_text())['controller_dh']
PARK=np.array([.07,-.272,.510])
DOWN=np.array([[0.,1,0],[1.,0,0],[0.,0,-1]])
def frame(r,t):
    out=np.eye(4)
    out[:3,:3]=r
    out[:3,3]=t
    return out

def tool(angle,lean=0.):
    return Rotation.from_euler('z',angle,degrees=True).as_matrix()@Rotation.from_euler('y',lean,degrees=True).as_matrix()@DOWN

def fk(model,q,g=.145):
    return model.forward(model.angles(np.array([[*q,g]])))[0]

def solve(model,seed,pos,rot):
    def residual(q):
        f=fk(model,q)[6]
        return np.r_[f[:3,3]-pos,.25*Rotation.from_matrix(f[:3,:3]@rot.T).as_rotvec()]
    ans=least_squares(residual,seed,gtol=1e-11,max_nfev=65)
    if np.linalg.norm(ans.fun)>2.e-6 or (abs(ans.x)>[359,359,164.9,359,359,359]).any():
        raise ValueError('IK out of range')
    return ans.x

def park(model):
    return solve(model,[50,-14,120,-100,40,-91],PARK+[0,0,.8],DOWN)

def make_layer():
    s=Usd.Stage.CreateNew(str(TARGET))
    s.GetRootLayer().subLayerPaths=[os.path.relpath(SCENE,TARGET.parent)]
    UsdGeom.SetStageMetersPerUnit(s,1.)
    UsdGeom.SetStageUpAxis(s,UsdGeom.Tokens.z)
    s.SetDefaultPrim(s.GetPrimAtPath('/World'))
    w=right_models(s,DH)[0]
    base=w.pre[0,0]
    q=park(w)
    def place(path,m):
        xf=UsdGeom.Xformable(s.GetPrimAtPath(path))
        xf.ClearXformOpOrder()
        xf.AddTransformOp(opSuffix='single').Set(Gf.Matrix4d(m.T.tolist()))
    b=base.copy()
    b[:3,3]*=1000
    correction=b@np.linalg.inv(world(s,ARM+'/G6_base')@rotate('z',-90))
    for part in ('RobotMounts/Right','UpperFrame/MountArmRight','UpperFrame/MountBraceUpperRight','UpperFrame/MountBraceLowerRight'):
        p='/World/ProfileFrame/'+part
        m=np.linalg.inv(world(s,p.rsplit('/',1)[0]))@correction@world(s,p)
        m[:3,3]*=.001
        place(p,m)
    place(ARM,base)
    poses=fk(w,q)
    for i,name in enumerate(BODIES):
        Usd.ModelAPI(s.GetPrimAtPath(ARM+"/"+name)).SetKind(Kind.Tokens.component)
        place(ARM+'/'+name,np.linalg.inv(base)@poses[i])
        if not i or i>7:continue
        j=s.GetPrimAtPath(ARM+'/joints/'+JOINTS[i])
        for k,m in enumerate([w.pre[0,i],np.linalg.inv(w.post[0,i])]):
            v=Rotation.from_matrix(m[:3,:3].copy()).as_quat()
            j.GetAttribute('physics:localPos'+str(k)).Set(Gf.Vec3f(*m[:3,3]))
            j.GetAttribute('physics:localRot'+str(k)).Set(Gf.Quatf(float(v[3]),Gf.Vec3f(*v[:3])))
        if i<=6:
            for key in ['drive:angular:physics:targetPosition','state:angular:physics:position']:
                assert j.GetAttribute(key).Set(float(q[i-1]))
    s.GetRootLayer().Save()
    guard=Workcell(s)
    pt=np.array([[0]*6+[.145],[*q,.145]])
    guard.segment(pt,pt,'sim park')
    np.testing.assert_allclose(guard.half[1],w.half[0],atol=2.e-6,rtol=0.)
    np.testing.assert_allclose(poses,guard.forward(guard.angles(pt))[1],atol=2.e-7,rtol=0.)
    print('STAGE OK',q.round(3))

POSES=[("standing","站立","standing upright",0,0,0,90),
       ("left_side","左侧躺","lying on its left side",0,-90,0,0),
       ("right_side","右侧躺","lying on its right side",0,90,180,180),
       ("face_up","仰卧","lying face up",-90,0,90,0),
       ("face_down","俯卧","lying face down",90,0,-90,180)]
def spec(i):
    k=i%5
    nth=(i//5)%20
    group=i//100
    kind,zh,en,roll,pitch,z,yaw=POSES[k]
    rng=np.random.default_rng(20261213+i)
    radius=.099*np.sqrt((nth%4+rng.uniform(.04,.96))/4.)
    theta=2*np.pi*((nth//4+rng.uniform(.05,.95))/5.+k*.193+nth%4*.077)
    pos=START+radius*np.array([np.cos(theta),np.sin(theta)])
    return dict(id=i%100,attempt=group,kind=kind,x=float(pos[0]),y=float(pos[1]),yaw=yaw,
          pose=[*list(pos*1000),0.,roll,pitch,z+yaw],
          task_zh=f"奶娃{zh}，用右臂把它放到蓝色贴纸上。",
          task=f"The yellow plush is {en}. Pick it up with the right arm and place it on the blue sticker.",
          split="validation" if nth in (4,15) else "train")

def teacher(w,c,lean=0.):
    standing=c['kind']=='standing'
    side=c['kind'] in ('left_side','right_side','head_right')
    angle=(c['yaw']+(90 if standing else 0)+90)%180-90
    if angle==-90:angle=-90.
    g=.044 if standing else .086 if side else .076
    closed=.034 if standing else .068 if side else .064
    f=fk(w,np.zeros(6),g)
    reach=(np.linalg.inv(f[6])@f[9])[2,3]+.023
    rot=tool(angle,lean)
    shift=Rotation.from_euler('z',c['yaw'],degrees=True).apply([0,-.003,0] if standing else [-.005 if c['kind']=='head_right' else .005,0.,0.])[:2]
    height=.151 if standing else .042 if side else .047
    a=np.r_[c['x'],c['y'],.8+height]-rot[:,2]*reach
    b=np.r_[GOAL,.8+height]-rot[:,2]*reach
    a[:2]+=shift;b[:2]+=shift
    up=np.array([0.,0.,.081 if standing else .105])
    q=park(w)
    out=[np.r_[q,.145]]
    def move(nextq,gap,minimum):
        prev=out[-1];n=max(minimum,int(np.ceil(1.54*np.max(abs(nextq-prev[:6]))*20/36)))
        end=np.r_[nextq,gap]
        for u in np.linspace(0,1,n+1)[1:]:out.append(prev+(end-prev)*(u*u*(3-2*u)))
    start=solve(w,q,a+up,rot)
    move(start,.145,40)
    def cart(p0,p1,gap,minimum):
        qs=[out[-1][:6]]
        for u in np.linspace(0,1,13)[1:]:
            qs.append(solve(w,qs[-1],p0+(p1-p0)*u,rot))
        path=CubicSpline(np.linspace(0,1,13),np.array(qs))
        n=minimum
        for _ in range(6):
            t=np.linspace(0,1,n+1)
            block=path(t*t*(3-2*t))
            ratio=abs(np.diff(block,axis=0)).max()*20/36
            if ratio<=1:break
            n=int(np.ceil(n*ratio*1.015))
        if n>150:raise ValueError('IK discontinuity')
        out.extend(np.column_stack([block[1:],np.full(n,gap)]))
    cart(a+up,a,.145,32)
    move(out[-1][:6],closed,23)
    move(out[-1][:6],closed,7)
    cart(a,a+up,closed,34)
    cart(a+up,b+up,closed,58)
    cart(b+up,b+[0,0,.004],closed,36)
    move(out[-1][:6],.145,22)
    cart(b+[0,0,.004],b+up,.145,33)
    move(out[-1][:6],.145,15)
    actions=np.array(out)
    if np.abs(np.diff(actions[:,:6],axis=0)).max()>1.81:raise ValueError('overspeed')
    actions[:,6]*=1000
    return actions

def check(w,guards,actions):
    pts=actions[:,None,:].copy()
    pts[:,:,6]/=1000
    left=np.array([0.,0.,0.,0.,0.,0.,.145])
    for j,(first,second) in enumerate(zip(pts,pts[1:])):
        guards[0].segment(np.vstack((left,first)),np.vstack((left,second)),str(j))
        guards[1].segment(first,second,str(j))

def main():
    if not TARGET.exists():make_layer()
    orig=Usd.Stage.Open(str(SCENE))
    w,other=right_models(orig,DH)
    stage=Usd.Stage.Open(str(TARGET))
    guards=Workcell(stage),other
    for arg in sys.argv[1:]:
        c=spec(int(arg))
        for lean in [-8.,-12.,-5.,0.,8.,-14.,14.]:
            try:
                actions=teacher(w,c,lean)
                check(w,guards,actions)
            except (ValueError,ClearanceError) as e:
                print('REJECT',arg,lean,str(e)[:120])
                continue
            print('PASS',arg,c['kind'],len(actions),lean)
            c.update(lean=lean)
            np.savez(ROOT/f'run/plan_{arg}.npz',actions=actions,case=json.dumps(c))
            break
if __name__=='__main__':main()
