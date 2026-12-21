from pathlib import Path
import numpy as np
from pxr import Usd,UsdGeom,UsdShade
import json
base=Path(__file__).parent
links=['RightArm/G6_base']+['RightArm/G6_link'+str(i) for i in range(1,7)]+['RightArm/LB80_ToolSide','RightArm/AG105_LeftSwing','RightArm/AG105_RightSwing','RightArm/AG105_LeftPad','RightArm/AG105_RightPad','YellowToy']
def color(p):
    mat=UsdShade.MaterialBindingAPI(p).ComputeBoundMaterial()[0]
    if mat:
        sh=mat.ComputeSurfaceSource()[0]
        if sh and sh.GetInput('diffuseColor'):return np.array(sh.GetInput('diffuseColor').Get())
    return np.array([.74,.8,.815])
def geometry(p):
    t=p.GetTypeName()
    if t=='Cube':
        a=UsdGeom.Cube(p).GetSizeAttr().Get()*.5
        v=np.array([[x,y,z] for z in (-a,a) for y in (-a,a) for x in (-a,a)])
        faces=np.array([[0,2,3,1],[4,5,7,6],[0,1,5,4],[2,6,7,3],[0,4,6,2],[1,3,7,5]])
        return v,faces[:,[0,1,2,2,3,0]].reshape(-1,3),None,None
    if t=='Cylinder':
        cyl=UsdGeom.Cylinder(p)
        h=cyl.GetHeightAttr().Get()*.5
        r=cyl.GetRadiusAttr().Get()
        m=24;a=np.arange(m)*2*np.pi/m
        v=np.vstack([np.c_[r*np.cos(a),r*np.sin(a),a*0+z] for z in (-h,h)]+[[[0,0,-h],[0,0,h]]])
        v=np.roll(v,('X','Y','Z').index(cyl.GetAxisAttr().Get())-2,axis=1)
        i=np.arange(m);j=(i+1)%m
        return v,np.vstack([np.c_[i,j,j+m],np.c_[i,j+m,i+m],np.c_[i*0+2*m,j,i],np.c_[i*0+2*m+1,i+m,j+m]]),None,None
    m=UsdGeom.Mesh(p)
    v=np.array(m.GetPointsAttr().Get())
    count=np.array(m.GetFaceVertexCountsAttr().Get())
    fs=np.array(m.GetFaceVertexIndicesAttr().Get())
    assert np.max(count)==np.min(count)
    tri=fs.reshape(-1,3) if count[0]==3 else fs.reshape(-1,4)[:,[0,1,2,2,3,0]].reshape(-1,3)
    n=np.array(m.GetNormalsAttr().Get() or [])
    if len(n)!=len(v):n=None
    c=None
    for child in p.GetChildren():
        if child.IsA(UsdGeom.Subset):
            if c is None:c=np.tile(color(p),(len(v),1))
            c[tri[np.array(UsdGeom.Subset(child).GetIndicesAttr().Get())].ravel()]=color(child)
    return v,tri,n,c
def export(num,face):
    stage=Usd.Stage.Open('sim_ros2/preview/beam_camera_100/%02d.usda'%num)
    cache=UsdGeom.XformCache()
    M=lambda p:np.array(cache.GetLocalToWorldTransform(p)).T
    init=np.stack([M(stage.GetPrimAtPath('/World/'+v)) for v in links]+[np.eye(4)])
    vert=[];index=[];k=0
    for p in stage.Traverse():
        name=str(p.GetPath())
        if name.endswith('/RightWristCamera'):wrist=np.linalg.inv(init[6])@M(p)
        if name.endswith('/BeamCamera'):beam=M(p)
        if not p.IsA(UsdGeom.Gprim) or UsdGeom.Imageable(p).ComputeVisibility()=='invisible' or UsdGeom.Imageable(p).ComputePurpose()=='guide':continue
        if name.startswith('/World/Stuffing/'):continue
        group=next((i for i,path in enumerate(links) if name.startswith('/World/'+path+'/')),13)
        v,tri,n,c=geometry(p)
        xf=np.linalg.inv(init[group])@M(p)
        v=v@xf[:3,:3].T+xf[:3,3]
        if c is None:c=np.tile(color(p),(len(v),1))
        if n is None:
            a,b,g=v[tri].transpose(1,0,2)
            nf=np.cross(b-a,g-a)
            n=np.stack([np.bincount(tri.ravel(),weights=np.repeat(u,3),minlength=len(v)) for u in nf.T],1)
        else:n=n@np.linalg.inv(xf[:3,:3])
        n/=np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1.e-18)
        meta=np.zeros((len(v),3))
        meta[:,0]=group
        if group==12:
            nm=p.GetName()
            meta[:,1]=1 if nm.startswith(('FlatHead','FlatPileHeadHoney','FlatWhite','FlatRim','FlatEye','FlatGlint','FlatTear','FlatBrow')) else (2 if nm in ['FlatBody','FlatPileBodyHoney'] else 0)
            free=p.GetAttribute('plush:freeZ')
            if free:meta[:,2]=np.array(free.Get())-v[:,2]
        vert.append(np.column_stack((v,n,c,meta)).astype('f'))
        index.append(tri+k);k+=len(v)
    vert=np.vstack(vert);index=np.vstack(index).astype('i')
    print(face,vert.shape,index.shape,beam,wrist)
    with (base/(face+'.bin')).open('wb') as f:
        np.array([len(vert),index.size],dtype='i').tofile(f)
        vert.tofile(f);index.tofile(f)
    np.savez(base/(face+'.npz'),init=init,wrist=wrist,beam=beam,links=links)
export(3,'up');export(1,'down')

