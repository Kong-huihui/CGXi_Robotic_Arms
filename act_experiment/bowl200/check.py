"""Recompute physically measured episode outcomes independently of the collector."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

from metrics import measure,tracking
from task import Case, GOAL, HZ, INSTRUCTION, KINDS, ORIGIN, RADIUS, ROOT, group, split

DATA=ROOT/"data"
RESULTS=ROOT/"results"
CAMS=["Overhead","Left wrist","Right wrist"]

def axes(q):
    x,y,z,w=q.astype(float)
    crown=np.array([2*(x*z+w*y),2*(y*z-w*x),1-2*(x*x+y*y)])
    face=-np.array([2*(x*y-w*z),1-2*(x*x+z*z),2*(y*z+w*x)])
    return crown,face

def check_start(c,q):
    crown,face=axes(q)
    expected={
        "standing":([0,0,1],[0,-1,0]),
        "left_side":([-1,0,0],[0,-1,0]),
        "right_side":([-1,0,0],[0,1,0]),
        "face_up":([-1,0,0],[0,0,1]),
        "face_down":([-1,0,0],[0,0,-1]),
        "crown_right":([1,0,0],[0,1,0]),
    }
    a=np.deg2rad(c.yaw)
    R=np.array([[np.cos(a),-np.sin(a),0],[np.sin(a),np.cos(a),0],[0,0,1]])
    errors=[np.degrees(np.arccos(np.clip(v@R@r,-1.,1.))) for v,r in zip((crown,face),expected[c.kind])]
    assert max(errors)<4.,(c,errors)
    return max(errors)

def sha256(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for buf in iter(lambda:f.read(4*1024**2),b""):
            h.update(buf)
    return h.hexdigest()

def verify(folder,corners,full=False):
    meta=json.loads((folder/"episode.json").read_text())
    c=Case(**meta["case"])
    assert folder.name==f"episode_{c.idx:03d}" and group(c.idx)==c.kind
    assert meta["goal"]==list(GOAL) and meta["goal_type"]=="inside_bowl_any_orientation"
    assert meta["instruction"]==INSTRUCTION and meta["cameras"]==CAMS
    assert meta["pose_mm_deg"]==c.pose() and meta["split"]==split(c.idx)
    assert (meta["fps"],meta["physics_hz"],meta["grip_percent"])==(20,240,20)
    n=meta["steps"]
    with np.load(folder/"signals.npz",allow_pickle=False) as f:
        d=dict(f.items())
    for k,shape in dict(state=(n,14),action=(n,14),phase=(n,),pose=(n,7),
                        compression_mm=(n,4),force_N=(n,4),touch=(n,2,2),bowl_touch=(n,),
                        final=(7,),final_gap=(2,)).items():
        assert d[k].shape==shape,(k,d[k].shape)
        if k!="phase":assert np.isfinite(d[k]).all(),k
    assert np.array_equal(d["time_s"],np.arange(n)/HZ)
    assert np.allclose(np.linalg.norm(d["pose"][:,3:],axis=1),1,atol=1e-5)
    score=measure(c,d["pose"],d["touch"],d["final"],d["final_gap"],d["bowl_touch"],
                  meta["pad_bowl_contacts"],corners)
    assert score["success"] and all(np.allclose(v,meta[k],rtol=1e-5,atol=1e-5) for k,v in score.items()),score
    assert (d["force_N"].max(axis=0)>1.).all() and (np.array(meta["contacts"])>0).all()
    q=d["action"].reshape(-1,2,7)
    speed=float(np.abs(np.diff(q[:,:,:6],axis=0)).max()*HZ)
    assert speed<38.001 and np.abs(q[:,:,2]).max()<165.
    assert q[:,:,6].min()>0. and q[:,:,6].max()<=145.01
    motion=tracking(d["state"],d["action"])
    assert motion["smooth"], motion
    angle=check_start(c,d["pose"][0,3:])
    tilt=float(np.degrees(np.arccos(np.clip(axes(d["final"][3:])[0][2],-1.,1.))))
    rgb=np.load(folder/"rgb.npy",mmap_mode="r")
    assert rgb.shape==(n,3,160,256,3) and rgb.dtype==np.uint8
    sample=rgb[::30,::,::3,::3].astype(np.float32)
    assert np.all(np.abs(np.diff(sample,axis=0)).mean((2,3,4)).max(axis=0)>1)
    if full:
        assert ((rgb.max(axis=(2,3,4)).astype(int)-rgb.min(axis=(2,3,4)))>10).all()
    x,y=score["start_center"][:2]
    return dict(episode=c.idx,split=meta["split"],kind=c.kind,steps=n,
                x_mm=round(x*1000,4),y_mm=round(y*1000,4),radius_mm=score["radius_mm"],
                roll_deg=c.angles()[0],pitch_deg=c.angles()[1],yaw_deg=c.angles()[2],
                initial_error_deg=round(float(angle),4),lift_mm=score["lift_mm"],
                shared_steps=score["shared"],final_tilt_deg=round(tilt,3),
                distance_mm=score["center_distance_mm"],bottom_mm=score["bottom_mm"],
                peak_joint_deg_s=round(speed,4),trial=c.trial,**motion,
                directory=folder.name)

def run(full=True):
    folders=sorted(DATA.glob("episode_*"))
    if full: assert [p.name for p in folders]==[f"episode_{i:03d}" for i in range(200)]
    rows=[]
    hashes={}
    corners=np.load(RESULTS/"corners.npy")
    for p in folders:
        try: rows.append(verify(p,corners,full))
        except Exception:
            print("FAILED",p.name)
            raise
        if full:
            for f in ("episode.json","signals.npz","rgb.npy"):
                hashes[f"data/{p.name}/{f}"]=sha256(p/f)
            if len(rows)%50==0: print("Audited",len(rows))
    assert len({(r["x_mm"],r["y_mm"]) for r in rows})==len(rows)
    pts=np.array([[r["x_mm"],r["y_mm"]] for r in rows])
    radii=np.array([r["radius_mm"] for r in rows])
    angles=np.arctan2(*(pts-np.array(ORIGIN)*1000).T[::-1])
    counts=Counter(r["kind"] for r in rows)
    splits=Counter(r["split"] for r in rows)
    total=sum(r["steps"] for r in rows)
    summary=dict(episodes=len(rows),steps=total,images=3*total,seconds=total/HZ,by_pose=counts,
        by_split=splits,origin_mm=[-148,-272],radius_limit_mm=200,goal_mm=[205,-272],
        min_xy_mm=pts.min(axis=0).tolist(),max_xy_mm=pts.max(axis=0).tolist(),
        range_mm=[float(radii.min()),float(radii.max())],
        per_50mm_ring=np.histogram(radii,bins=np.arange(5)*50)[0].tolist(),
        per_45deg_sector=np.histogram(angles,bins=np.linspace(-np.pi,np.pi,9))[0].tolist(),
        final_tilt_over_45_deg=sum(r["final_tilt_deg"]>45 for r in rows),
        max_pose_error_deg=max(r["initial_error_deg"] for r in rows),
        max_joint_deg_s=max(r["peak_joint_deg_s"] for r in rows),
        max_actual_deg_s=max(r["actual_peak_deg_s"] for r in rows),
        max_tracking_error_deg=max(r["tracking_error_deg"] for r in rows),
        bytes=sum(f.stat().st_size for p in folders for f in p.iterdir()))
    print(json.dumps(summary,ensure_ascii=False))
    if full:
        assert counts==dict(zip(KINDS,[80,24,24,24,24,24]))
        assert splits==dict(train=180,validation=20)
        assert len({r["yaw_deg"] for r in rows if r["kind"]=="standing"})==80
        assert radii.max()>=199.9 and radii.max()<=RADIUS*1000 and min(summary["per_45deg_sector"])>0
        with (RESULTS/"index.csv").open("w",newline="") as f:
            out=csv.DictWriter(f,list(rows[0]))
            out.writeheader()
            out.writerows(rows)
        (RESULTS/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n")
        for f in ("corners.npy","CGXi_Bowl.usda","index.csv","summary.json"):
            hashes["results/"+f]=sha256(RESULTS/f)
        (RESULTS/"sha256.txt").write_text("".join(f"{h}  {f}\n" for f,h in hashes.items()))
    return rows,summary

if __name__=="__main__":
    run("--partial" not in sys.argv)
