"""Report separately on the simulator teacher, held-out runs and offline predictions."""
from pathlib import Path
import hashlib
import json
import subprocess
from types import SimpleNamespace
import numpy as np
from episodes import summarize

ROOT=Path(__file__).resolve().parent
OUT=ROOT/"results"

def read(path):
    return json.loads(path.read_text())

def video_info(movie):
    record=json.loads(subprocess.check_output(["/usr/bin/ffprobe","-v","error","-select_streams","v:0",
        "-show_entries","stream=nb_frames,r_frame_rate,width,height","-of","json",str(movie)]))["streams"][0]
    assert record["r_frame_rate"]=="20/1"
    return record

def preview(folder):
    """Three synchronized, unaugmented raw camera streams in their original order."""
    output=OUT/"demos"
    output.mkdir(exist_ok=True)
    movie=output/(folder.name+".mp4")
    rgb=np.load(folder/"rgb.npy",mmap_mode="r")
    if not movie.exists() or movie.stat().st_mtime < (folder/"rgb.npy").stat().st_mtime:
        with subprocess.Popen(["/usr/bin/ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24",
                       "-s","768x160","-framerate","20","-i","pipe:0","-an","-c:v","libx264",
                       "-threads","4","-crf","16","-preset","veryfast","-pix_fmt","yuv420p",
                       "-movflags","+faststart",str(movie)],stdin=subprocess.PIPE) as encoder:
            for frame in rgb:
                encoder.stdin.write(frame.transpose(1,0,2,3).tobytes())
            encoder.stdin.close()
            assert encoder.wait()==0
    assert int(video_info(movie)["nb_frames"])==len(rgb)==680

def validate(folder):
    meta=read(folder/"episode.json")
    with np.load(folder/"signals.npz") as s:
        n=len(s["state"])
        assert n==meta["steps"] and np.isfinite(s["prediction"]).all()
        result=summarize(SimpleNamespace(**meta),s["pose"],s["touch"],s["final"],s["final_gap"])
        assert all(result[k]==meta[k] for k in result)
        p=s["pose"].astype(float)
        x,y,z,w=p[:,3:].T
        up=1-2*(x*x+y*y)
        center_height=1000*(p[:,2]+.093*up-.8)
        tilt=np.degrees(np.arccos(np.clip(up,-1,1)))
        curves=np.column_stack((center_height,tilt,s["state"][:,[6,13]])).round(2).tolist()
        contacts=np.flatnonzero(s["touch"][:,0,:].all(axis=1))
        result["first_grasp_s"]=float(contacts[0])/20 if len(contacts) else None
    return result,curves

def report():
    train=read(OUT/"training.json")
    metrics=read(OUT/"metrics.json")
    assert train["config"]["train_ids"]==[*range(16),*range(20,25)]
    assert metrics["validation_ids"]==list(range(16,20))
    assert len(train["log"])==train["config"]["epochs"]
    demos,tests,curves=[],[],{}
    for i in [20,21,22,23,24,25,16,17,18,19]:
        teacher=20<=i<=24
        d=(ROOT/"data" if teacher else OUT/"test")/f"episode_{i:02d}"
        score,curves[i]=validate(d)
        if teacher:
            assert score["success"]
            preview(d)
        (demos if teacher else tests).append(score)
    assert not any(d["start"]==tests[0]["start"] for d in demos)
    movie=OUT/"test/episode_25/fixed.mp4"
    assert int(video_info(movie)["nb_frames"])==tests[0]["steps"]
    joint=tests[0]["joint_contact_s"]
    time=joint[len(joint)//2] if joint else min(20.4,(tests[0]["steps"]-1)/20)
    subprocess.run(["/usr/bin/ffmpeg","-v","error","-y","-ss",str(time),"-i",str(movie),"-frames:v","1","-q:v","2",str(movie.with_suffix(".jpg"))],check=True)
    result=dict(trained=train["config"],metrics=metrics,demonstrations=demos,tests=tests,
                upright_success=sum(t["success"] for t in tests[1:]),side_success=tests[0]["success"],
                model_sha256=hashlib.sha256((OUT/"pretrained_model/model.safetensors").read_bytes()).hexdigest())
    (OUT/"summary.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    payload=json.dumps(dict(**result,curves=curves,log=train["log"]),ensure_ascii=False,allow_nan=False)
    (OUT/"report.html").write_text((ROOT/"review.html.in").read_text().replace("/*DATA*/null",payload))
    print("REPORT",tests[0]["success"],result["upright_success"],result["model_sha256"])

if __name__=="__main__":
    for folder in sorted((ROOT/"data").glob("episode_*")):
        if (folder/"episode.json").exists():
            preview(folder)
            print("PREVIEW",folder.name,flush=True)
