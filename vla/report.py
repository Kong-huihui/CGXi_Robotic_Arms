"""A local review page. The videos are previews, the lossless tensors feed training."""
import json
import subprocess

import numpy as np

from .dataset import BASE, DATA, RUN, episode, metadata
from .tasks import tasks, INSTRUCTION


def preview(folder):
    video = folder/"views.mp4"
    if video.exists() and video.stat().st_mtime > (folder/"rgb.npy").stat().st_mtime:
        return
    frames = np.load(folder/"rgb.npy",mmap_mode="r")
    cmd = ["ffmpeg","-v","error","-nostdin","-y","-f","rawvideo","-pix_fmt","rgb24",
           "-s","768x160","-framerate","20","-i","pipe:0","-threads","3",
           "-c:v","libx264","-crf","18","-preset","veryfast","-pix_fmt","yuv420p",
           "-movflags","+faststart",str(folder/"views.tmp.mp4")]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
        for image in frames:
            proc.stdin.write(image.transpose(1,0,2,3).tobytes())
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("Video encoder failed")
    (folder/"views.tmp.mp4").replace(video)


def export():
    infos, report = [], []
    for task in tasks():
        folder = episode(task.episode)
        info = metadata(task.episode)
        preview(folder)
        infos.append(info)
        with np.load(folder/"signals.npz") as d:
            gripper = d["state"][:,[6,13]]
            force = d["force_N"].reshape(540,2,2).mean(2)
            pose = (d["pose"][:,:3]-[0,0,.8])*1000
            values = np.column_stack((pose,gripper,force))
            phases = {int(i):str(t) for i,t in enumerate(d["phase"]) if i==0 or d["phase"][i-1]!=t}
            report.append(dict(id=task.episode,split=task.split, error=round(info["placement_error_mm"],2),
                               phases=phases, rows=values.round(2).tolist()))
    assert {x["instruction"] for x in infos} == {INSTRUCTION}
    assert len({tuple(x["start"]) for x in infos}) == 20
    (DATA/"episodes.jsonl").write_text("".join(json.dumps(x,ensure_ascii=False)+"\n" for x in infos))
    training = json.loads((RUN/"training.json").read_text())
    metrics = json.loads((RUN/"metrics.json").read_text())
    trials = {}
    for key in ("episode","visual"):
        files = [BASE/"runs"/"rollout"/f"{key}_{i:02d}.json" for i in metrics["val_ids"]]
        if all(f.exists() for f in files):
            trials[key] = [json.loads(f.read_text()) for f in files]
    payload = dict(instruction=INSTRUCTION,episodes=report,metrics=metrics,trials=trials,
                   loss=[x["loss"] for x in training["log"]])
    page = (BASE/"viewer.html").read_text().replace("/*DATA*/null",json.dumps(payload,ensure_ascii=False))
    (BASE/"report.html").write_text(page)
    print("Report ready", BASE/"report.html",len(infos),"episodes")


if __name__ == "__main__":
    export()
