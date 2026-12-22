"""Inference service. Reads RGB+state only, in a separate CPU-only LeRobot process."""
from pathlib import Path
import contextlib,sys,os
import numpy as np
import cv2,torch
from bank import act,HEIGHT,WIDTH

def load(path):
    from lerobot.configs.policies import PreTrainedConfig
    config=PreTrainedConfig.from_pretrained(str(path),local_files_only=True)
    config.device="cpu"
    config.pretrained_backbone_weights=None
    with contextlib.redirect_stdout(sys.stderr):
        p=act.ACTPolicy.from_pretrained(str(path),config=config,strict=True,local_files_only=True)
    assert list(config.image_features)==act.KEYS
    assert list(config.image_features[act.KEYS[0]].shape)==[3,HEIGHT,WIDTH]
    p.model.backbone.to(memory_format=torch.channels_last)
    return p.eval()

@torch.inference_mode()
def serve(path):
    torch.set_num_threads(3)
    torch.set_num_interop_threads(1)
    cv2.setNumThreads(1)
    p=load(path)
    a,b=sys.stdin.buffer,sys.stdout.buffer
    images=np.empty((1,3,HEIGHT,WIDTH,3),np.uint8)
    b.write(b'READY\n')
    b.flush()
    while True:
        flag=a.read(1)
        if not flag:break
        if flag==b'R':
            p.reset()
            continue
        assert flag==b'O'
        x=torch.from_numpy(np.frombuffer(a.read(56),'<f4').copy()).reshape(1,14)
        raw=np.frombuffer(a.read(3*160*256*3),np.uint8).reshape(3,160,256,3)
        for src,dst in zip(raw,images[0]):
            cv2.resize(src,(WIDTH,HEIGHT),dst=dst,interpolation=cv2.INTER_AREA)
        action=p.select_action(act.observation(torch.from_numpy(images),x))
        assert action.shape==(1,14) and torch.isfinite(action).all()
        b.write(action.numpy().astype('<f4').tobytes())
        b.flush()

if __name__=='__main__':
    serve(Path(sys.argv[1]))
