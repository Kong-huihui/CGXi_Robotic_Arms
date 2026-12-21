"""Build separate LeRobot 2.1 roots. Use two-view RGB and right C6 state/action only."""
import os
import shutil
import json
import subprocess
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from rgb_data import CACHE, CAMS, ROOT, TRAIN, VAL, META, OUT, aligned, write

SIM=ROOT.parent/"c6_nailong_20261218/gr00t/data"
DST=ROOT.parent/"c6_real_sim_1to5_20261218"
VIEWS=["observation.images."+k for k in CAMS]
SEED=20261218


def read(path):
    return json.loads(path.read_text())


def encode(dest,rgb):
    dest.parent.mkdir(exist_ok=True,parents=True)
    cmd=["ffmpeg","-v","error","-nostdin","-n","-f","rawvideo","-pix_fmt","rgb24",
         "-s","256x144","-r","20","-i","pipe:0","-vf","pad=256:256:0:56:black",
         "-an","-c:v","libx264","-threads","2","-crf","16","-preset","fast","-pix_fmt","yuv420p",str(dest)]
    subprocess.run(cmd,input=rgb.tobytes(),check=True)
    cap=cv2.VideoCapture(str(dest),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,1])
    assert cap.isOpened() and cap.get(cv2.CAP_PROP_FPS)==20
    errors=[]
    for a in rgb:
        ok,frame=cap.read()
        assert ok and frame.shape==(256,256,3)
        errors.append(cv2.norm(frame[56:200,:,::-1],a,cv2.NORM_L1)/a.size)
    assert not cap.read()[0] and np.mean(errors)<6
    cap.release()


def paths(base,info,i):
    args=dict(episode_chunk=0,episode_index=i)
    return (base/info["data_path"].format(**args),
            [base/info["video_path"].format(**args,video_key=k) for k in VIEWS])


def split(base,domain,part,ids):
    dest=base/domain/part
    meta=dest/"meta"
    meta.mkdir(parents=True)
    source=SIM/"train/meta"
    for f in ("modality.json","tasks.jsonl"):shutil.copyfile(source/f,meta/f)
    task=read(source/"tasks.jsonl")["task"]
    spec=read(source/"info.json")
    assert spec["fps"]==20 and spec["total_episodes"]==190
    lengths=[META["episodes"][i-1]["rows"] if domain=="real" else 1444 for i in ids]
    offsets=np.cumsum([0]+lengths)
    spec.update(total_frames=sum(lengths),total_episodes=len(ids),total_videos=len(ids)*2,
                splits={part:f"0:{len(ids)}"})
    write(meta/"info.json",spec)
    write(meta/"source_ids.json",ids)
    simmap={sid:(folder,j) for folder in [SIM/"train",SIM/"validation"]
            for j,sid in enumerate(read(folder/"meta/source_ids.json"))}
    with (meta/"episodes.jsonl").open("x") as f:
        for n,length in enumerate(lengths):
            print(json.dumps(dict(episode_index=n,tasks=[task],length=length)),file=f)

    def export(i):
        sid=ids[i]
        n=lengths[i]
        pq_path,vid=paths(dest,spec,i)
        pq_path.parent.mkdir(parents=True,exist_ok=True)
        if domain=="real":
            data=aligned(sid)
            values={"observation.state":data["state"],"action":data["action"]}
            rgb=np.load(CACHE/f"{sid:02}.npy",mmap_mode="r")
            assert rgb.shape==(n,2,144,256,3)
            for j,path in enumerate(vid):encode(path,rgb[:,j])
        else:
            folder,src=simmap[sid]
            assert part!="train" or folder==SIM/"train"
            parquet,original=paths(folder,spec,src)
            table=pq.read_table(parquet)
            np.testing.assert_allclose(table["timestamp"].to_numpy(),np.arange(n)/20,atol=1e-5)
            values={k:np.stack(table[k].to_numpy()) for k in ["observation.state","action"]}
            for inp,path in zip(original,vid,strict=True):
                path.parent.mkdir(parents=True,exist_ok=True)
                os.link(inp,path)
        t=np.arange(n,dtype="int64")
        fields=dict(timestamp=(t/20).astype("float32"),frame_index=t,episode_index=np.full_like(t,i),
                    index=t+offsets[i],task_index=np.zeros_like(t))
        for k,a in values.items():
            assert a.shape==(n,7) and np.isfinite(a).all() and a.dtype==np.float32
            fields[k]=pa.FixedSizeListArray.from_arrays(a.ravel(),7)
        tab=pa.table(fields)
        pq.write_table(tab,pq_path)
        assert tab.equals(pq.read_table(pq_path))
        if domain=="real":print("RGB",part,sid,n)
    with ThreadPoolExecutor(3) as pool:list(pool.map(export,range(len(ids))))
    return dict(ids=ids,rows=sum(lengths),windows=sum(n-15 for n in lengths))


def main():
    assert read(OUT/"verified_data.json")["rows"]==24858
    assert not DST.exists()
    base=DST.with_name(DST.name+f".build-{os.getpid()}")
    base.mkdir()
    train=read(SIM/"train/meta/source_ids.json")
    valid=read(SIM/"validation/meta/source_ids.json")
    assert sorted(train+valid)==list(range(1,201)) and len(valid)==10
    ids=np.random.default_rng(SEED).permutation(train).tolist()
    manifest=dict(seed=SEED,real_hash=hashlib.sha256((ROOT/"SHA256SUMS").read_bytes()).hexdigest())
    for domain,training,validation in [("sim",ids[:135],valid+ids[135:140]),("real",TRAIN,VAL)]:
        assert set(training).isdisjoint(validation)
        manifest[domain]={}
        for part,which in [("train",training),("validation",validation)]:
            manifest[domain][part]=split(base,domain,part,which)
    assert manifest["real"]["train"]["windows"]==21955
    assert manifest["sim"]["train"]["windows"]==135*1429
    write(base/"sources.json",manifest)
    base.rename(DST)
    print("MIX EXPORTED",DST)


if __name__=="__main__":main()
