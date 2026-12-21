"""Registered RGB and optical depth from the same dual-camera rasterization."""
import os
from functools import lru_cache
from pathlib import Path
import subprocess

import numpy as np
from rua_harness.vision.cameras import Camera
from rua_harness.vision.rgbd import DepthView
from rua_harness.vision.sam3_client import Segment
import views

WORK = Path(os.environ["FAST_RUA_WORK"])
NAMES = ("over_shoulder", "wrist")


def compile_renderer(source=None, binary=WORK/"rgbd", depth=True):
    # Read the two pinhole buffers before the RGB-only lens distortion shader.
    src = source or (views.ASSETS/"draw.cpp").read_text()
    start = src.index("  glDisable(GL_DEPTH_TEST);glBindFramebuffer(GL_FRAMEBUFFER,small)")
    end = src.index("  f++;", start)
    src = src[:start] + """
  out.resize(w*2*h*4);
  for(int pass=0; pass<2; ++pass){
    glReadPixels(0,0,w,2*h,pass?GL_DEPTH_COMPONENT:GL_RGBA,
                 pass?GL_FLOAT:GL_UNSIGNED_BYTE,out.data());
    assert(glGetError()==GL_NO_ERROR);
    if(fwrite(out.data(),1,out.size(),stdout)!=out.size())return 3;
  }
""" + src[end:]
    if not depth:
        src = src.replace("pass<2","pass<1")
    subprocess.run(["g++","-O2","-x","c++","-","-lGL","-lEGL","-o",str(binary)],
                   input=src.encode(),check=True)


def render(obs, face, step):
    assert np.array_equal(obs["links"], views.cache[face]["links"][:-1])
    p = obs["plush"][:1]
    packet = views.matrices(face,obs["arms"][:1],p,obs["comp"][:1],np.clip((p[:,2]-.847)/.021,0,1))
    poses = np.linalg.inv(packet[0,224:256].reshape(2,4,4).astype(float))
    raw = subprocess.check_output([WORK/"rgbd",face+".bin"],cwd=views.ASSETS,input=packet.tobytes(),
        env=dict(os.environ,__GL_SHADER_DISK_CACHE="0",
                 __EGL_VENDOR_LIBRARY_FILENAMES="/usr/share/glvnd/egl_vendor.d/10_nvidia.json"))
    n = 2*528*896
    rgb = np.frombuffer(raw,"u1",count=4*n).reshape(2,528,896,4)[:,:,:,:3]
    d = np.frombuffer(raw,"f",offset=4*n).reshape(2,528,896)
    z = .0080032/(1.00040016-d)
    z[d>=1] = 0
    return {c:DepthView(c,rgb[i].copy(),z[i],Camera(c,426.,poses[i],896,528),
                        np.zeros_like(z[i],bool),step=step) for i,c in enumerate(NAMES)}


class Sam:
    def __init__(self, device="cpu"):
        import torch
        from transformers import Sam3Model,Sam3Processor
        torch.set_num_threads(6)
        self.device = torch.device(device)
        self.processor = Sam3Processor.from_pretrained(WORK/"sam3",local_files_only=True)
        self.detector = Sam3Model.from_pretrained(WORK/"sam3",local_files_only=True).eval().to(self.device)
        self.tracker = None

    def health(self):
        return {"ok": True}

    def close(self):
        self.features.cache_clear()

    @lru_cache(maxsize=2)
    def features(self,shape,raw):
        from PIL import Image
        image = Image.fromarray(np.frombuffer(raw,"u1").reshape(shape))
        pixels = self.processor.image_processor(images=image,return_tensors="pt").pixel_values
        return self.detector.get_vision_features(pixels.to(self.device))

    def segment(self,image,*,text=None,points=None,labels=None,box=None,max_masks=8,min_score=0.,multimask=None):
        import torch
        from PIL import Image
        with torch.inference_mode():
            if text is not None:
                # features() already preprocesses the image on a cache miss.
                inp = self.processor(original_sizes=[list(image.shape[:2])], text=text, return_tensors="pt")
                inp = inp.to(self.device)
                features = self.features(image.shape,image.tobytes())
                result = self.processor.post_process_instance_segmentation(
                    self.detector(**inp,vision_embeds=features),threshold=max(.25,min_score),mask_threshold=.5,
                    target_sizes=inp.original_sizes.tolist())[0]
                masks,scores = result["masks"],result["scores"]
            else:
                if self.tracker is None:
                    from transformers import Sam3TrackerModel,Sam3TrackerProcessor
                    self.tracker = Sam3TrackerModel.from_pretrained(WORK/"sam3",local_files_only=True).eval().to(self.device)
                    self.proc = Sam3TrackerProcessor.from_pretrained(WORK/"sam3",local_files_only=True)
                kw = {}
                if points:
                    kw.update(input_points=[[list(map(list,points))]],
                              input_labels=[[list(labels) if labels is not None else [1]*len(points)]])
                if box is not None:
                    kw.update(input_boxes=[[list(box)]])
                inp = self.proc(images=Image.fromarray(image),return_tensors="pt",**kw)
                out = self.tracker(**inp.to(self.device),multimask_output=multimask if multimask is not None else box is None)
                masks = self.proc.post_process_masks(out.pred_masks,inp.original_sizes)[0][0]
                scores = out.iou_scores[0,0]
            found = []
            for m,s in zip(masks,scores,strict=True):
                mask = m.cpu().numpy().astype(bool)
                y,x = np.nonzero(mask)
                if len(y) and s>=min_score:
                    bounds = tuple(map(int,(x.min(),y.min(),x.max(),y.max())))
                    found.append(Segment(mask,float(s),bounds,len(y)))
            return sorted(found,key=lambda a:-a.score)[:max_masks]
