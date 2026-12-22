"""Render a fourth, observer-only product without running the editor viewport in parallel."""
import numpy as np
from pxr import Gf,Usd,UsdGeom
import omni.ui as ui
import omni.replicator.core as rep
import warp as wp
from workcell_cameras import WIDE

class Monitor:
    def __init__(self,stage,cams):
        self.stage=stage
        self.cams=cams
        self.index=None
        self.device=None
        self.provider=ui.ByteImageProvider()
        self.window=ui.Window("ACT  |  Live camera",width=1292,height=750,position_x=51,position_y=52,
                              raster_policy=ui.RasterPolicy.NEVER)
        with self.window.frame:
            self.image=ui.ImageWithProvider(self.provider,fill_policy=ui.IwpFillPolicy.IWP_PRESERVE_ASPECT_FIT)
        path="/World/ACT_Observer"
        with Usd.EditContext(stage,stage.GetSessionLayer()):
            self.camera=UsdGeom.Camera.Define(stage,path)
            if not self.camera.GetOrderedXformOps():
                self.camera.AddTransformOp()
            self.camera.CreateHorizontalApertureAttr(20.96)
            self.camera.CreateVerticalApertureAttr(11.79)
            self.camera.CreateFocalLengthAttr(16.)
            self.camera.CreateClippingRangeAttr(Gf.Vec2f(.01,20.))
            self.camera.CreateFStopAttr(0.)
        self.view("Close up")
        self.product=rep.create.render_product(path,(1280,720))
        self.rgb=rep.AnnotatorRegistry.get_annotator("rgb")
        self.rgb.attach(self.product)

    def view(self,key):
        self.index={"Overhead":0,"Left wrist":1,"Right wrist":2}.get(key)
        if self.index is None:
            eye,aim=WIDE if key=="Wide" else ((-.09,-1.08,1.205),(.005,-.272,.978))
            with Usd.EditContext(self.stage,self.stage.GetSessionLayer()):
                matrix=Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye),Gf.Vec3d(*aim),Gf.Vec3d(0,0,1)).GetInverse()
                self.camera.GetOrderedXformOps()[0].Set(matrix)
        self.window.visible=True

    def refresh(self):
        a=(self.rgb if self.index is None else self.cams.rgb[self.index]).get_data()
        if a.ndim!=3 or a.shape[-1]!=4 or a.size==0: return
        self.device=wp.array(np.ascontiguousarray(a),dtype=wp.uint8,device="cuda:0")
        self.provider.set_bytes_data_from_gpu(self.device.ptr,[a.shape[1],a.shape[0]])

    def close(self):
        self.window.visible=False
        self.rgb.detach(self.product)
        self.product.destroy()
        self.window.destroy()
