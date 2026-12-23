"""In-memory USD editing. Keep the links of the toy aligned to its changing pose."""
import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom
from yellow_toy import TOY
from plush import LINKS

PIVOT = Gf.Vec3d(0,0,.093)
TABLE = .8
DEFAULT = (-148.,-272.,0.,0.,-90.,0.)


class Placement:
    def __init__(self, stage):
        self.stage = stage
        self.toy = stage.GetPrimAtPath(TOY)
        self.layer = stage.GetRootLayer()
        self.nodes = {}
        self.edit_order = {}
        self.pose = list(DEFAULT)
        origin = self.toy.GetAttribute("xformOp:translate").Get()
        corners = []
        # Bound the actual collision boxes (in the rest frame), not the render mesh.
        with Usd.EditContext(stage, self.layer):
            for path in [TOY,*LINKS]:
                node = stage.GetPrimAtPath(path)
                xf = UsdGeom.Xformable(node)
                offset = node.GetAttribute("xformOp:translate").Get() - origin
                self.nodes[path] = (node,offset)
                for child in node.GetChildren():
                    if not child.IsA(UsdGeom.Cube):
                        continue
                    box = UsdGeom.Xformable(child).GetLocalTransformation()
                    h = .5*UsdGeom.Cube(child).GetSizeAttr().Get()
                    for x in (-h,h):
                        for y in (-h,h):
                            for z in (-h,h):
                                corners.append(box.Transform(Gf.Vec3d(x,y,z))+offset-PIVOT)
                if path == TOY:
                    common = UsdGeom.XformCommonAPI(node)
                    assert common.SetPivot(Gf.Vec3f(0,0,.093))
                    assert common.SetRotate(Gf.Vec3f(0))
                self.edit_order[path] = list(xf.GetXformOpOrderAttr().Get())
                node.CreateAttribute("xformOp:orient", Sdf.ValueTypeNames.Quatd).Set(Gf.Quatd(1))
        self.corners = np.array(corners)
        assert len(corners)>=72
        self.edit(DEFAULT)

    @staticmethod
    def clearance(rot):
        # Use the same small settling distances as the upright and side demonstrations.
        return .0004 if rot[2,2]>.99 else .004

    def support(self,rot):
        return TABLE - float(np.min(self.corners @ rot[:,2])) + self.clearance(rot)

    def edit(self, pose):
        with Usd.EditContext(self.stage,self.layer):
            for node,_ in self.nodes.values():
                node.CreateAttribute("xformOp:translate", Sdf.ValueTypeNames.Double3)
                node.CreateAttribute("xformOp:orient", Sdf.ValueTypeNames.Quatd)
            self.toy.CreateAttribute("xformOp:translate:pivot",Sdf.ValueTypeNames.Float3).Set(Gf.Vec3f(0,0,.093))
            self.toy.CreateAttribute("xformOp:rotateXYZ",Sdf.ValueTypeNames.Float3)
            self.toy.GetAttribute("xformOpOrder").Set(self.edit_order[TOY])
        self.apply(pose)

    def apply(self,values):
        # The editable transform pivots about the body centre instead of the feet.
        p=np.asarray(values,dtype=float)
        if p.shape!=(6,) or not np.isfinite(p).all():
            raise ValueError("Invalid pose")
        x,y,z,roll,pitch,yaw=p
        with Usd.EditContext(self.stage,self.layer):
            self.toy.GetAttribute("xformOp:rotateXYZ").Set(Gf.Vec3f(float(roll),float(pitch),float(yaw)))
            matrix=UsdGeom.Xformable(self.toy).GetLocalTransformation()
            rot=np.array(matrix)[:3,:3]
            center=Gf.Vec3d(float(x*.001),float(y*.001),self.support(rot)+max(0.,z)*.001)
            self.toy.GetAttribute("xformOp:translate").Set(center-PIVOT)
            self.align(center,matrix.ExtractRotationQuat().GetNormalized(),False)
        self.pose=list(p)
        self.previous=self.read()

    def read(self):
        pos=self.toy.GetAttribute("xformOp:translate").Get()+PIVOT
        angles=self.toy.GetAttribute("xformOp:rotateXYZ").Get()
        return np.array([*pos,*angles],dtype=float)

    def sync_gizmo(self):
        value=self.read()
        if np.allclose(value,self.previous,atol=1e-7,rtol=0):
            return False
        x,y,h,roll,pitch,yaw=value
        # A rotation from the viewport keeps the previous lift above the tabletop.
        z=self.pose[2]
        if abs(h-self.previous[2])>1.e-7:
            rot=np.array(UsdGeom.Xformable(self.toy).GetLocalTransformation())[:3,:3]
            z=max(0.,(h-self.support(rot))*1000)
        self.apply([x*1000,y*1000,z,roll,pitch,yaw])
        return True

    def align(self,center,quat,playing):
        rotation=Gf.Rotation(quat)
        with Sdf.ChangeBlock():
            for path,(node,offset) in self.nodes.items():
                if not playing and path==TOY:
                    continue
                node.GetAttribute("xformOp:translate").Set(center+rotation.TransformDir(offset-PIVOT))
                node.GetAttribute("xformOp:orient").Set(quat)
                node.GetAttribute("xformOpOrder").Set(["xformOp:translate","xformOp:orient"])

    def commit_for_physics(self):
        self.sync_gizmo()
        matrix=UsdGeom.Xformable(self.toy).GetLocalTransformation()
        center=matrix.Transform(PIVOT)
        quat=matrix.ExtractRotationQuat().GetNormalized()
        with Usd.EditContext(self.stage,self.layer):
            self.align(center,quat,True)
        self.initial_center=np.array(center)
        return np.array(quat.Transform(Gf.Vec3d(0,0,1)))
