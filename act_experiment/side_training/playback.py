"""Observer camera and local pipe to the independent LeRobot worker."""
from pathlib import Path
import os
import subprocess
import numpy as np
ROOT=Path(__file__).resolve().parent
class Recording:
    """Additional fixed observer, never passed to the policy."""
    def __init__(self,stage,folder):
        folder.mkdir(exist_ok=True,parents=True)
        import omni.replicator.core as rep
        from pxr import Gf,Usd,UsdGeom
        with Usd.EditContext(stage,stage.GetSessionLayer()):
            path="/World/ACT_Observer"
            camera=UsdGeom.Camera.Define(stage,path)
            matrix=Gf.Matrix4d().SetLookAt(Gf.Vec3d(-.09,-1.08,1.205),
                        Gf.Vec3d(.005,-.272,.978),Gf.Vec3d(0,0,1)).GetInverse()
            camera.AddTransformOp().Set(matrix)
            camera.CreateHorizontalApertureAttr(20.96)
            camera.CreateVerticalApertureAttr(11.79)
            camera.CreateFocalLengthAttr(16.)
            camera.CreateClippingRangeAttr(Gf.Vec2f(.01,20.))
            camera.CreateFStopAttr(0.)
        self.product=rep.create.render_product(path,(1280,720))
        self.rgb=rep.AnnotatorRegistry.get_annotator("rgb")
        self.rgb.attach(self.product)
        self.proc=subprocess.Popen(["/usr/bin/ffmpeg","-hide_banner","-loglevel","error",
            "-y","-f","rawvideo","-pix_fmt","rgb24","-s","1280x720","-framerate","20",
            "-i","pipe:0","-an","-c:v","libx264","-threads","4","-preset","veryfast",
            "-crf","17","-pix_fmt","yuv420p","-movflags","+faststart",str(folder/"fixed.mp4")],
            stdin=subprocess.PIPE,env={"PATH":"/usr/bin:/bin","HOME":os.environ["HOME"]})

    def capture(self):
        frame=self.rgb.get_data()
        assert frame.shape[:2]==(720,1280) and frame.dtype==np.uint8
        self.proc.stdin.write(frame[:,:,:3].tobytes())

    def close(self):
        self.proc.stdin.close()
        self.rgb.detach(self.product)
        self.product.destroy()
        if self.proc.wait(timeout=30):
            raise RuntimeError("Failed to encode simulation recording")


class Client:
    def __init__(self):
        env={k:v for k,v in os.environ.items() if k in (
            "HOME","TMPDIR","XDG_RUNTIME_DIR","XDG_CACHE_HOME","XDG_CONFIG_HOME","XDG_DATA_HOME",
            "TORCH_HOME","CUDA_CACHE_PATH","PYTHONNOUSERSITE","PYTHONDONTWRITEBYTECODE",
            "HF_HUB_OFFLINE","HF_HOME","HF_HUB_DISABLE_TELEMETRY","LANG","OMP_NUM_THREADS",
            "OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","CUDA_VISIBLE_DEVICES")}
        env["PATH"]="/usr/bin:/bin"
        self.proc=subprocess.Popen([str(ROOT.parent/".env/bin/python"),"-B","-u",
                                    str(ROOT/"learn.py"),"serve"],
                                   stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=env,cwd=ROOT)
        if self.proc.stdout.readline()!=b"READY\n":
            raise RuntimeError("LeRobot policy did not load")

    def predict(self, state, images):
        stream=self.proc.stdin
        stream.write(b"O"+state.astype("<f4").tobytes()+images.tobytes())
        stream.flush()
        result=np.frombuffer(self.proc.stdout.read(14*4),dtype="<f4")
        if result.shape!=(14,) or not np.isfinite(result).all():
            raise RuntimeError("Invalid ACT output")
        return result

    def close(self):
        self.proc.stdin.close()
        if self.proc.wait(timeout=20):
            raise RuntimeError("ACT subprocess exited early")


