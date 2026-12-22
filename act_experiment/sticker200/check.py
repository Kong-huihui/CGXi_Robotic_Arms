"""Recompute physically measured episode outcomes independently of the collector."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys

import cv2
import numpy as np

from metrics import measure,tracking
from task import Case, GOAL, HZ, INSTRUCTION, KINDS, ORIGIN, RADIUS, TARGET_RADIUS, ROOT, group, split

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

def overhead_size(first_frame):
    # Estimate the toy's visible size in the overhead camera. These values are
    # diagnostics only, never model inputs, task labels or acceptance conditions.
    result={}
    for width,height in [(256,160),(96,64),(192,120)]:
        a=cv2.resize(first_frame,(width,height),interpolation=cv2.INTER_AREA)
        r,g,b=np.moveaxis(a.astype(float),-1,0)
        y,x=np.where((r>135)&(r>b+65)&(g>b+40)&(r>g))
        result[f"yellow_w_{width}"]=int(np.ptp(x)+1) if len(x) else 0
        result[f"yellow_h_{width}"]=int(np.ptp(y)+1) if len(y) else 0
    return result

def verify(folder,corners,full=False):
    meta=json.loads((folder/"episode.json").read_text())
    c=Case(**meta["case"])
    assert folder.name==f"episode_{c.idx:03d}" and group(c.idx)==c.kind
    assert meta["goal"]==list(GOAL) and meta["goal_type"]=="standing_on_sticker"
    assert meta["instruction"]==INSTRUCTION and meta["cameras"]==CAMS
    assert meta["pose_mm_deg"]==c.pose() and meta["split"]==split(c.idx)
    assert (meta["fps"],meta["physics_hz"],meta["grip_percent"])==(20,240,20)
    n=meta["steps"]
    with np.load(folder/"signals.npz",allow_pickle=False) as f:
        d=dict(f.items())
    for k,shape in dict(state=(n,14),action=(n,14),phase=(n,),pose=(n,7),
                        compression_mm=(n,4),force_N=(n,4),touch=(n,2,2),table_touch=(n,),
                        final=(7,),final_gap=(2,)).items():
        assert d[k].shape==shape,(k,d[k].shape)
        if k!="phase":assert np.isfinite(d[k]).all(),k
    assert np.array_equal(d["time_s"],np.arange(n)/HZ)
    assert np.allclose(np.linalg.norm(d["pose"][:,3:],axis=1),1,atol=1e-5)
    score=measure(c,d["pose"],d["touch"],d["final"],d["final_gap"],d["table_touch"],
                  meta["pad_table_contacts"],corners)
    assert score["foot_extent_mm"]<=45.,score
    assert score["success"] and score["standing"] and all(np.allclose(v,meta[k],rtol=1e-5,atol=1e-5) for k,v in score.items()),score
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
    span=0
    if full:
        span=int(np.ptp(rgb,axis=(2,3,4)).min())
        assert span>10,span
    x,y=score["start_center"][:2]
    return dict(episode=c.idx,split=meta["split"],kind=c.kind,steps=n,min_frame_span=span,
                x_mm=round(x*1000,4),y_mm=round(y*1000,4),radius_mm=score["radius_mm"],
                roll_deg=c.angles()[0],pitch_deg=c.angles()[1],yaw_deg=c.angles()[2],
                initial_error_deg=round(float(angle),4),lift_mm=score["lift_mm"],
                shared_steps=score["shared"],final_tilt_deg=round(tilt,3),
                distance_mm=score["center_distance_mm"],bottom_mm=score["bottom_mm"],
                sole_radius_mm=score["foot_extent_mm"],foot_height_mm=score["foot_height_mm"],
                max_tilt_deg=score["max_tilt_deg"],
                peak_joint_deg_s=round(speed,4),trial=c.trial,**motion,
                directory=folder.name,**overhead_size(rgb[0,0]))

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
        by_split=splits,origin_mm=[-45,-272],radius_limit_mm=100,goal_mm=[205,-272],sticker_radius_mm=50,
        min_xy_mm=pts.min(axis=0).tolist(),max_xy_mm=pts.max(axis=0).tolist(),
        range_mm=[float(radii.min()),float(radii.max())],
        per_25mm_ring=np.histogram(radii,bins=np.arange(5)*25)[0].tolist(),
        per_45deg_sector=np.histogram(angles,bins=np.linspace(-np.pi,np.pi,9))[0].tolist(),
        upright=len(rows),max_tilt_deg=max(r["max_tilt_deg"] for r in rows),
        max_sole_radius_mm=max(r["sole_radius_mm"] for r in rows),
        min_foot_clearance_mm=round(1000*TARGET_RADIUS-max(r["sole_radius_mm"] for r in rows),3),
        max_foot_height_mm=max(r["foot_height_mm"] for r in rows),
        max_center_error_mm=max(r["distance_mm"] for r in rows),
        median_center_error_mm=float(np.median([r["distance_mm"] for r in rows])),
        max_pose_error_deg=max(r["initial_error_deg"] for r in rows),
        max_joint_deg_s=max(r["peak_joint_deg_s"] for r in rows),
        max_actual_deg_s=max(r["actual_peak_deg_s"] for r in rows),
        max_tracking_error_deg=max(r["tracking_error_deg"] for r in rows),
        bytes=sum(f.stat().st_size for p in folders for f in p.iterdir()))
    if full: summary["min_frame_span"]=min(r["min_frame_span"] for r in rows)
    summary["train_steps"]=sum(r["steps"] for r in rows if r["split"]=="train")
    summary["validation_steps"]=total-summary["train_steps"]
    summary["yellow_bbox_median_px"]={}
    for label in ["standing","lying"]:
        group_rows=[r for r in rows if (r["kind"]=="standing")== (label=="standing")]
        if group_rows:
            summary["yellow_bbox_median_px"][label]={
                str(w):np.median([[r[f"yellow_w_{w}"],r[f"yellow_h_{w}"]] for r in group_rows],axis=0).tolist()
                for w in [256,96,192]}
    print(json.dumps(summary,ensure_ascii=False))
    if full:
        assert counts==dict(zip(KINDS,[80,24,24,24,24,24]))
        assert splits==dict(train=180,validation=20)
        assert len({r["yaw_deg"] for r in rows if r["kind"]=="standing"})==80
        assert radii.max()>=99.9 and radii.max()<=RADIUS*1000 and min(summary["per_45deg_sector"])>0
        with (RESULTS/"index.csv").open("w",newline="") as f:
            out=csv.DictWriter(f,list(rows[0]))
            out.writeheader()
            out.writerows(rows)
        (RESULTS/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n")
        for f in ("corners.npy","CGXi_Sticker.usda","index.csv","summary.json"):
            hashes["results/"+f]=sha256(RESULTS/f)
        (RESULTS/"sha256.txt").write_text("".join(f"{h}  {f}\n" for f,h in hashes.items()))
    return rows,summary

if __name__=="__main__":
    run("--partial" not in sys.argv)
