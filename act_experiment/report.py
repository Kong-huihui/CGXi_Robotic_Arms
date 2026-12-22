"""Build an offline comparison of measured Isaac Sim trajectories. No model inputs here."""
from pathlib import Path
import hashlib
import json
import subprocess
import numpy as np

ROOT=Path(__file__).resolve().parent
ACT=ROOT/"output/act"
SOURCE=ROOT.parent/"vla"


def read(p):
    return json.loads(p.read_text())


def verify(path,score,goal):
    with np.load(path) as data:
        assert np.isfinite(data["prediction"]).all()
        assert len(data["state"])==score["steps"] and score["replan_steps"]==1
        pose=data["pose"][:,:3].astype(float)
        delta=(data["final"][:3].astype(float)-[*goal,.8])*1000
        error=np.linalg.norm(delta)
        assert abs(error-score["final_error_mm"])<.006
        # Check chronological contact order and a stationary release, including near misses.
        lifted=pose[:,2]>.89
        both=data["touch"].all(axis=-1)
        jointly=np.flatnonzero(lifted & both.all(axis=1))
        assert len(jointly)==score["dual_contact_samples"]
        transfer=bool(len(jointly)>=2 and
                      (lifted[:jointly[0]] & both[:jointly[0],0]).any() and
                      (lifted[jointly[-1]+1:] & both[jointly[-1]+1:,1]).any())
        released=bool(data["final_gap"].min()>.14 and not data["touch"][-1].any()
                      and np.ptp(pose[-10:],axis=0).max()<.001 and abs(data["final"][6])>.95
                      and abs(delta[2])<1)
        assert score["success"]==(transfer and released and error<5.)
        return dict(start_mm=(1000*pose[0]).round(2).tolist(),delta_mm=delta.round(2).tolist(),
                    end_mm=(delta+np.array([*goal,.8])*1000).round(2).tolist(),
                    transfer=transfer,released=released,
                    furthest_left_mm=round(1000*(pose[0,0]-pose[:,0].min()),2),
                    shared_s=(jointly/20).tolist())


def extra_cases():
    cases=[]
    model=hashlib.sha256((ACT/"pretrained_model/model.safetensors").read_bytes()).hexdigest()
    metadata=[read(SOURCE/f"data/episode_{i:02d}/episode.json") for i in range(20)]
    goal=metadata[0]["goal"]
    for folder,i,x in (("shifted",20,-198),("near",21,-178)):
        if not (ACT/folder).exists():
            continue
        name=ACT/folder/f"episode_{i:02d}"
        score=read(name.with_suffix(".json"))
        assert score["weights_sha256"]==model and score["goal_mm"]==[205,-272,800]
        check=verify(name.with_suffix(".npz"),score,goal)
        assert check["start_mm"][:2]==[x,-272]
        assert all(m["start"]!=[x/1000,-.272] and m["goal"]==goal for m in metadata)
        movie=ACT/folder/"fixed.mp4"
        info=json.loads(subprocess.check_output(["/usr/bin/ffprobe","-v","error","-select_streams","v:0",
            "-show_entries","stream=nb_frames,r_frame_rate,width,height","-of","json",str(movie)]))["streams"][0]
        assert int(info["nb_frames"])==score["steps"] and info["r_frame_rate"]=="20/1"
        assert (info["width"],info["height"])==(1280,720)
        poster=movie.with_suffix(".jpg")
        subprocess.run(["/usr/bin/ffmpeg","-v","error","-ss",str(min(9.65,(score["steps"]-1)/20)),
                        "-i",str(movie),"-frames:v","1","-q:v","2","-y",str(poster)],check=True)
        cases.append({**score,**check,"movie":str(movie.relative_to(ROOT/"output")),
                      "poster":str(poster.relative_to(ROOT/"output"))})
    return cases


def side_case():
    folder=ACT/"side"
    if not folder.exists():
        return None
    score=read(folder/"episode_22.json")
    assert hashlib.sha256((ACT/"pretrained_model/model.safetensors").read_bytes()).hexdigest()==score["weights_sha256"]
    with np.load(folder/"episode_22.npz") as data:
        p=np.vstack((data["pose"],data["final"])).astype(float)
        assert len(p)==score["steps"]+1 and np.isfinite(data["prediction"]).all()
        x,y,z,w=p[:,3:].T
        axis=np.column_stack([2*(x*z+w*y),2*(y*z-w*x),1-2*(x*x+y*y)])
        centre=p[:,:3]+.093*axis
        assert np.allclose(centre[0],[-.148,-.272,.838],atol=.002)
        assert np.allclose(axis[0],[-1,0,0],atol=.05)
        assert abs(np.linalg.norm(centre-centre[0],axis=1).max()*1000-score["max_centre_motion_mm"])<.001
        assert abs(np.max(centre[:-1,2]-centre[0,2])*1000-score["max_lift_mm"])<.006
        tips=data["tips"][:,0]
        assert abs(tips[:,2].min()*1000-score["min_left_pad_midpoint_z_mm"])<.01
        i=int(np.argmin(tips[:,2]))
        score["low_s"]=i/20
        score["left_gap_min_mm"]=round(float(data["state"][:,6].min()),2)
        score["low_above_table_mm"]=round(1000*float(tips[i,2]) - 800,2)
        score["start_collider_height_mm"]=76
    movie=folder/"fixed.mp4"
    nframes=subprocess.check_output(["/usr/bin/ffprobe","-v","error","-select_streams","v:0",
          "-show_entries","stream=nb_frames","-of","csv=p=0",str(movie)])
    assert int(nframes)==score["steps"]
    subprocess.run(["/usr/bin/ffmpeg","-v","error","-ss",str(score["low_s"]),"-i",str(movie),
                    "-frames:v","1","-q:v","2","-y",str(folder/"fixed.jpg")],check=True)
    return score


def compare(cases):
    if len(cases)!=2:
        return
    out=ROOT/"output"
    font="/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
    filters=["[0:v]scale=960:540[a]","[1:v]scale=960:540[b]"]
    layout="[a][b]hstack=inputs=2,pad=1920:616:0:76:color=0x162e35"
    for x,case in zip((0,960),cases):
        dx=-148-case["start_mm"][0]
        text=f'左移 {dx:.0f} mm     /     X = {case["start_mm"][0]:.0f} mm'
        result=f'落点误差 {case["final_error_mm"]:.2f} mm'
        color="0x82ecd7" if case["success"] else "0xffb28b"
        layout+=f",drawtext=fontfile={font}:text='{text}':fontsize=32:fontcolor=white:x={x+26}:y=20"
        layout+=f",drawtext=fontfile={font}:text='{result}':fontsize=30:fontcolor={color}:x={x+934}-tw:y=22"
    filters.append(layout+",drawbox=x=958:y=0:w=4:h=ih:color=0x436971:t=fill")
    movie=out/"comparison.mp4"
    subprocess.run(["/usr/bin/ffmpeg","-v","error","-y","-i",str(out/cases[0]["movie"]),
                    "-i",str(out/cases[1]["movie"]),"-filter_complex",";".join(filters),"-an",
                    "-c:v","libx264","-preset","veryfast","-threads","6","-pix_fmt","yuv420p",
                    "-crf","17","-movflags","+faststart",str(movie)],check=True)
    subprocess.run(["/usr/bin/ffmpeg","-v","error","-ss","9.65","-i",str(movie),"-frames:v","1",
                    "-vf","scale=1152:-2","-q:v","2","-y",str(out/"comparison.jpg")],check=True)


def summarize():
    train=read(ACT/"training.json")
    metrics=read(ACT/"metrics.json")
    assert train["config"]["train_ids"]==list(range(16)) and metrics["validation_ids"]==list(range(16,20))
    assert train["config"]["policy"]=="lerobot.policies.act.modeling_act.ACTPolicy"
    trials=[]
    for i in metrics["validation_ids"]:
        name=f"episode_{i:02d}"
        folder=ACT/"rollout"
        tiny=SOURCE/"runs/rollout"
        score=read(folder/(name+".json"))
        prior=read(tiny/(name+".json"))
        curves=[]
        for file in (SOURCE/"data"/name/"signals.npz",tiny/(name+".npz"),folder/(name+".npz")):
            with np.load(file) as data:
                pose=data["pose"]
                curve=np.column_stack((pose[:,:3]*1000-[0,0,800],data["state"][:,[6,13]]))
                curves.append(curve.astype(float).round(2).tolist())
        meta=read(SOURCE/"data"/name/"episode.json")
        check=verify(folder/(name+".npz"),score,meta["goal"])
        assert np.allclose(check["start_mm"][:2],np.array(meta["start"])*1000,atol=.1)
        trials.append(dict(act=score,tiny=prior,paths=curves))
    extra=extra_cases()
    side=side_case()
    compare(extra)
    result=dict(act_success=sum(t["act"]["success"] for t in trials),
                tiny_success=sum(t["tiny"]["success"] for t in trials),attempts=len(trials),
                results=[dict(act=t["act"],tiny=t["tiny"]) for t in trials],additional_cases=extra,side=side)
    print(json.dumps(result,indent=2))
    (ACT/"summary.json").write_text(json.dumps(result,indent=2)+"\n")
    payload=dict(trials=trials,metrics=metrics,log=train["log"],extra=extra,side=side)
    html=(ROOT/"review.template").read_text().replace("/*DATA*/null",json.dumps(payload,allow_nan=False))
    (ROOT/"output/report.html").write_text(html)


if __name__=="__main__":
    summarize()
