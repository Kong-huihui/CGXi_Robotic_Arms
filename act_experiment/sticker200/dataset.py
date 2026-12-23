"""Memory-mapped RGB and episode-bounded action chunks for the project's LeRobot ACT."""
from bisect import bisect_right
from functools import lru_cache
import json
from pathlib import Path
import sys

import cv2
import numpy as np
import torch
from torch.utils.data import Dataset, default_collate

ROOT=Path(__file__).resolve().parent
KEYS=tuple("observation.images."+key for key in ("overhead","left_wrist","right_wrist"))

@lru_cache(maxsize=20)
def signals(path):
    with np.load(path/"signals.npz",allow_pickle=False) as f:
        return f["state"],f["action"]

@lru_cache(maxsize=32)
def video(path):
    return np.load(path/"rgb.npy",mmap_mode="r")

class StickerDataset(Dataset):
    def __init__(self,split="train",chunk_size=40,*,image_size=(96,64),allow_partial=False):
        if split not in ("train","validation") or chunk_size<1:
            raise ValueError("Expected train or validation and a positive chunk size")
        self.chunk_size=chunk_size
        self.image_size=image_size
        self.episodes=[]
        self.offsets=[0]
        self.split=split
        for folder in sorted((ROOT/"data").glob("episode_*")):
            meta=json.loads((folder/"episode.json").read_text())
            if meta["split"]!=split:continue
            assert meta["success"] and meta["goal_type"]=="standing_on_sticker"
            assert folder.name==f'episode_{meta["case"]["idx"]:03d}'
            self.episodes.append(folder)
            self.offsets.append(self.offsets[-1]+meta["steps"])
        if not allow_partial:
            assert len(self.episodes)=={"train":180,"validation":20}[split]

    def __len__(self):
        return self.offsets[-1]

    def __getitem__(self,index):
        if index<0 or index>=len(self):raise IndexError(index)
        ep=bisect_right(self.offsets,index)-1
        t=index-self.offsets[ep]
        path=self.episodes[ep]
        states,actions=signals(path)
        assert len(states)==len(actions)==self.offsets[ep+1]-self.offsets[ep]
        wanted=np.arange(self.chunk_size)+t
        result={
            "observation.state":torch.from_numpy(states[t].copy()),
            "action":torch.from_numpy(actions[np.minimum(wanted,len(actions)-1)]),
            "action_is_pad":torch.from_numpy(wanted>=len(actions)),
        }
        for key,rgb in zip(KEYS,video(path)[t]):
            scaled=cv2.resize(rgb,self.image_size,interpolation=cv2.INTER_AREA)
            result[key]=torch.from_numpy(scaled).permute(2,0,1).float().div_(255.)
        return result

def smoke():
    examples=[]
    seen=set()
    for name in ("train","validation"):
        ds=StickerDataset(name,allow_partial="--partial" in sys.argv)
        assert not seen.intersection(ds.episodes)
        seen.update(ds.episodes)
        for start,end in zip(ds.offsets,ds.offsets[1:]):
            first=ds[start]
            last=ds[end-1]
            assert not first["action_is_pad"].any() and last["action_is_pad"].sum()==ds.chunk_size-1
            assert torch.all(last["action"][0]==last["action"])
            if len(examples)<4: examples.extend([first,last])
        print(name,len(ds.episodes),"episodes",len(ds),"samples")
    batch=default_collate(examples)
    assert batch["observation.state"].shape==(4,14)
    assert batch["action"].shape==(4,40,14)
    assert all(batch[k].shape==(4,3,64,96) for k in KEYS)
    print("ACT batch:",{k:list(v.shape) for k,v in batch.items()})
    if "--forward" in sys.argv:
        # Offline API smoke test only. Never update the previous experiment's weights.
        sys.path.insert(0,str(ROOT.parent))
        import experiment
        policy=experiment.load(ROOT.parent/"vision_act"/"expanded").to("cpu").train()
        with torch.no_grad():
            loss,_=policy.forward(batch)
        assert torch.isfinite(loss).all()
        print("LeRobot ACT accepted the batch")

if __name__=="__main__":smoke()
