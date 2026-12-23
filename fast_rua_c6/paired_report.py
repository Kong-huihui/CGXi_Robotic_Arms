"""Build a portable, offline comparison of the paired Isaac trials."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import views

STRIDE = 16   # 60 Hz states -> 8x at 30 fps
H = 764
FAULT = {"none":"正常抓取","miss":"首次未闭合","slip":"提起时松爪"}
ACTIONS = {"place":"搬运","regrasp":"重抓","invalid":"调用无效"}


def backdrop(pair, step):
    page = Image.new("RGB",(548*len(pair)+24,H),"#0c1b27")
    pen = ImageDraw.Draw(page)
    def label(x,y,text,size=19,color="#deebfa"):
        font=ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",size,index=2)
        pen.text((x,y),text,font=font,fill=color,anchor="lm")
    label(22,28,f'Fast-RUA   /   {pair[0]["id"]:02d}     ·     Isaac Sim',22)
    label(402,28,"上排  横梁      下排  右腕      |      8 倍速",18,"#97b1c5")
    for lane,row in enumerate(pair):
        x=20+548*lane
        label(x,76,FAULT[row["fault"]],22,"#89dfcf" if not lane else "#ffd38b")
        checks=[c for c in row["checks"] if c["step"]<=step]
        if checks:
            event = checks[-1]
            action = ACTIONS[event["applied"]["decision"]]
            if len(checks)>1 and action=="重抓":
                action="重抓次数用尽"
            elif len(checks)==1 and action=="重抓" and step>=1344:
                action="重新定位后试抓" if len(row["checks"])>1 else "未生成新路径"
            label(x+174,76,f"第 {len(checks)} 次判断    {action}",19)
        else:
            label(x+174,76,"首次试抓",19)
        result = "落纸" if row["placed"] else "未完成"
        label(x,728,f'最终{result}     距纸心 {row["final_mm"]:.1f} mm     最高抬升 {row["max_mm"]:.1f} mm',
              18,"#8aebc6" if row["placed"] else "#ffaf8e")
    return np.asarray(page)


def packets(state,face,j,stride=STRIDE):
    pose=state["pose"][:,j]
    free=0.
    expansion=[]
    for v in np.clip((pose[:,2]-.847)/.021,0,1):
        free=min(v, free-np.expm1(-1/3)*(v-free))
        expansion.append(free)
    s=slice(None,None,stride)
    return views.matrices(face,state["arm"][s,j],pose[s],state["comp"][s,j],np.array(expansion)[s])


def movie(state,rows,i,target):
    n=sum(r["fault"]=="none" for r in rows)
    ids=list(range(i,len(rows),n))
    pair=[rows[j] for j in ids]
    face=pair[0]["face"]
    assert all(r["face"]==face and r["id"]==pair[0]["id"] for r in pair)
    streams=[packets(state,face,j) for j in ids]
    backgrounds={k:backdrop(pair,k) for k in [0,672,1344,2016]}
    width=backgrounds[0].shape[1]
    cmd=["ffmpeg","-nostdin","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24",
         "-s",f"{width}x{H}","-r","30","-i","-","-an","-c:v","libx264","-threads","5",
         "-preset","fast","-crf","19","-pix_fmt","yuv420p","-movflags","+faststart",str(target)]
    with views.draw(face) as renderer, subprocess.Popen(cmd,stdin=subprocess.PIPE) as video:
        for k,frames in enumerate(zip(*streams,strict=True)):
            sec=k*STRIDE/60.
            page=backgrounds[max(t for t in backgrounds if t<=sec*20)].copy()
            cv2.putText(page,f"SIM   {sec:5.1f} s",(908,36),
                        cv2.FONT_HERSHEY_DUPLEX,.68,(216,234,245),1,cv2.LINE_AA)
            for lane,frame in enumerate(frames):
                renderer.stdin.write(frame.tobytes())
                renderer.stdin.flush()
                rgb=np.frombuffer(renderer.stdout.read(424*480*4),"u1").reshape(480,424,4)[:,:,:3]
                x=20+548*lane
                page[104:400,x:x+532]=cv2.resize(rgb[26:174,52:318],(532,296))
                page[404:700,x:x+532]=cv2.resize(rgb[256:456,32:392],(532,296))
            video.stdin.write(page.tobytes())
    if renderer.returncode or video.returncode:
        raise RuntimeError(f"Rendering failed for {target}")


def build(base,dest,*,videos=True):
    dest.mkdir(parents=True,exist_ok=True)
    data=base/"control"
    summary=json.loads((data/"scores.json").read_text())
    rows=summary["rows"]
    if videos:
        with np.load(data/"results.npz") as d:
            state={key:d[key] for key in ["pose","arm","comp"]}
        for i in range(sum(r["fault"]=="none" for r in rows)):
            target=dest/f"case_{i+1:02d}.mp4"
            movie(state,rows,i,target)
            print(target,flush=True)
    for row in rows:
        if row["fault"]=="none":
            for camera in ("wrist","beam"):
                name = f'{camera}_rgb_{row["id"]}.png'
                shutil.copyfile(base/name,dest/name)
        if row["retry_id"] is not None:
            name=f'rgb_{row["retry_id"]}.png'
            shutil.copyfile(data/"retry"/name,dest/("retry_"+name))
        for event in row["checks"]:
            shutil.copyfile(data/event["image"],dest/event["image"])
    shutil.copyfile(data/"scores.json",dest/"scores.json")
    template=Path(__file__).with_name("feedback.html").read_text()
    if dest.resolve().parent==Path(__file__).resolve().with_name("results"):
        other,title = ("feedback","首轮配对对照") if summary["validation"] else ("validation","新摆位验证")
        links = f'<p><a href="../index.html">初版定位对照</a>　·　<a href="../{other}/index.html">{title} ↗</a></p>'
        template=template.replace("<!--RELATED-->",links)
    page=template.replace("@@DATA@@",json.dumps(summary,ensure_ascii=False).replace("<",r"\u003c"))
    (dest/"index.html").write_text(page)
    print(dest/"index.html")


if __name__=="__main__":
    base=Path(sys.argv[1]).resolve()
    target=Path(sys.argv[2]) if len(sys.argv)>2 else base/"report"
    build(base,target,videos="--page-only" not in sys.argv[3:])
