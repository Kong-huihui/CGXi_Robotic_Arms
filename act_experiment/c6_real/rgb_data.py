"""Decode only the paired real RGB frame indices from accepted demonstrations."""
import hashlib
import json
import os
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import cv2
import numpy as np

ROOT = Path(os.environ["ACT_DATA"])
OUT = Path(os.environ["ACT_OUT"])
CACHE = OUT / "rgb"
META = json.loads((ROOT / "dataset.json").read_text())
IDS = list(range(1,31))
VAL = META["validation"]
TRAIN = [i for i in IDS if i not in VAL]
CAMS = META["cameras"]
HEIGHT, WIDTH = 144, 256
assert CAMS == ["beam","right_wrist"] and len(VAL)==3 and len(TRAIN)==27 and 2 in TRAIN
assert [r["id"] for r in META["episodes"]] == IDS
SUMS = {line.split()[1]:line.split()[0] for line in (ROOT/"SHA256SUMS").read_text().splitlines()}
assert len(SUMS)==91 and hashlib.sha256((ROOT/"dataset.json").read_bytes()).hexdigest()==SUMS["dataset.json"]
cv2.setNumThreads(1)


def write(path, value):
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(value,indent=2,allow_nan=False)+"\n")
    tmp.replace(path)


def source(i):
    return ROOT/f"run{i:02}"


def files(i):
    return [source(i)/"aligned.npz", *(source(i)/"raw"/(k+".mp4") for k in CAMS)]


def verify(i):
    for f in files(i):
        if hashlib.sha256(f.read_bytes()).hexdigest()!=SUMS[str(f.relative_to(ROOT))]:
            raise RuntimeError(f"sha256 mismatch {f}")


def aligned(i):
    with np.load(files(i)[0],allow_pickle=False) as d:
        data=dict(d)
    meta=META["episodes"][i-1]
    assert data["state"].shape==data["action"].shape==(meta["rows"],7)
    for name in ["state","action","obs_time"]:
        assert np.isfinite(data[name]).all()
    assert np.all(np.diff(data["obs_time"])>0)
    for k in CAMS:
        idx=data[k+"_index"]
        assert np.all(np.diff(idx)>=0) and 0<=idx[0]<=idx[-1]<meta["views"][k]["frames"]
    return data


def cache(i):
    verify(i)
    d=aligned(i)
    n=len(d["state"])
    target=CACHE/f"{i:02}.npy"
    if target.is_file():
        assert np.load(target,mmap_mode="r").shape==(n,2,HEIGHT,WIDTH,3)
        return
    rgb=np.empty((n,2,HEIGHT,WIDTH,3),dtype=np.uint8)
    for view,k in enumerate(CAMS):
        idx=d[k+"_index"]
        cap=cv2.VideoCapture(str(files(i)[view+1]),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,2])
        assert cap.isOpened()
        pos=j=0
        while True:
            ok,frame=cap.read()
            if not ok:break
            assert frame.shape==(240,424,3)
            while pos<n and idx[pos]==j:
                rgb[pos,view]=cv2.resize(frame,(WIDTH,HEIGHT),interpolation=cv2.INTER_AREA)[:,:,::-1]
                pos+=1
            j+=1
        cap.release()
        assert j==META["episodes"][i-1]["views"][k]["frames"] and pos==n
    tmp=target.with_suffix(".part.npy")
    np.save(tmp,rgb)
    tmp.replace(target)
    print("DECODED",i,n,flush=True)


if __name__=="__main__":
    CACHE.mkdir(exist_ok=True)
    pending=IDS.copy()
    start=time.monotonic()
    with ThreadPoolExecutor(3) as pool:
        while pending:
            ready=[i for i in pending if all(p.is_file() for p in files(i))]
            if not ready:
                if time.monotonic()-start>3600:raise TimeoutError(pending)
                time.sleep(2)
                continue
            list(pool.map(cache,ready))
            pending=[i for i in pending if i not in ready]
    write(OUT/"verified_data.json",dict(episodes=IDS,rows=sum(e["rows"] for e in META["episodes"]),
          sha256=hashlib.sha256((ROOT/"SHA256SUMS").read_bytes()).hexdigest(),resolution=[WIDTH,HEIGHT]))
    print("ALL RGB READY")
