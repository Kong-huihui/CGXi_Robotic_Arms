"""Audit all episodes and check that saved single-observation inference matches batch scoring."""
import json

import cv2
import numpy as np

from .dataset import RUN, DATA, episode, metadata
from .policy import ARM, JAW, load_policy
from .tasks import tasks, INSTRUCTION

def audit():
    rows = []
    for task in tasks():
        m = metadata(task.episode)
        folder = episode(task.episode)
        rgb = np.load(folder/"rgb.npy",mmap_mode="r")
        assert rgb.shape == (540,3,160,256,3) and rgb.dtype == np.uint8
        assert np.min(rgb.max(axis=(2,3,4))) > 50
        assert m["instruction"] == INSTRUCTION and m["placement_error_mm"] < 5
        assert m["shared_steps"] >=12 and np.min(m["contacts"])>0
        with np.load(folder/"signals.npz") as z:
            x = z["action"]
            assert np.allclose(z["time_s"],np.arange(540)/20)
            assert np.abs(np.diff(x[:,ARM],axis=0)).max() <= 38/20+.0001
            assert x[:,JAW].min()>=.05 and x[:,JAW].max()<=145.01
            assert np.linalg.norm(z["pose"][0,:2]-task.start)<.001
            assert np.linalg.norm(z["pose"][-1,:2]-task.goal)<.005
            assert np.all(z["pose"][240:403,2]>.9)
            assert np.all(z["force_N"][214:275,:2]>0.) and np.all(z["force_N"][365:425,2:]>0.)
            assert np.count_nonzero(np.min(z["force_N"],axis=1)>.1)>=2
            assert np.max(abs(z["compression_mm"][-1]))<.1
            rows.append((m["steps"],m["placement_error_mm"],z["pose"][300,2]-.8))
        cap = cv2.VideoCapture(str(folder/"views.mp4"))
        assert cap.isOpened() and int(cap.get(cv2.CAP_PROP_FRAME_COUNT))==540
        assert cap.get(cv2.CAP_PROP_FPS)==20
        for frame in (0,190,310,480):
            cap.set(cv2.CAP_PROP_POS_FRAMES,frame)
            ok,preview = cap.read()
            assert ok
            original = rgb[frame].transpose(1,0,2,3).reshape(160,768,3)
            assert np.abs(original.astype(float)-preview[:,:,::-1]).mean()<10
        cap.release()
    n,err,lift = np.array(rows).T
    print("DATA_OK",len(rows),"episodes",int(n.sum()),"samples", int(n.sum()*3),"RGB frames")
    print("PLACEMENT_MM mean, max", err.mean(), err.max(), "HANDOFF_Z_MM",lift.min()*1000,lift.max()*1000)
    assert len((DATA/"episodes.jsonl").read_text().splitlines())==20
    assert len({t.start for t in tasks()})==20 and len({t.goal for t in tasks()})==1
    cfg=json.loads((RUN/"training.json").read_text())["config"]
    model=load_policy(RUN/"model.pt")
    pred=np.load(RUN/"predictions.npz")
    assert sorted(cfg["train_ids"])==list(range(16))
    assert pred["ids"].tolist()==list(range(16,20))
    outputs=pred["action"]
    assert outputs.shape==(4,540,20,14) and np.isfinite(outputs).all()
    for j,i in enumerate(pred["ids"]):
        folder=episode(i)
        rgb=np.load(folder/"rgb.npy",mmap_mode="r")
        q=np.load(folder/"signals.npz")["state"]
        for t in (0,30,174,300,539):
            y=model.predict(rgb[t],INSTRUCTION,q[max(0,t-20):t+1])
            np.testing.assert_allclose(y,outputs[j,t],atol=.025,rtol=.002)
    print("MODEL_OK",cfg["parameters"],"parameters,",cfg["epochs"],"epochs")

if __name__ == "__main__":
    audit()
