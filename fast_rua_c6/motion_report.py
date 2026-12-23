"""Portable offline evidence. Replay the measured simulation state, not planned poses."""
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import motion_score
from paired_report import packets
import views

WIDTH,HEIGHT=1200,726
MINT=(108,235,199)
GOLD=(251,199,119)


def graph(xy,x0,top,equal):
    center=xy.min(axis=0)+np.ptp(xy,axis=0)/2
    scale=np.array([325.,144.])/np.maximum(np.ptp(xy,axis=0),8.)
    if equal:
        scale[:]=scale.min()
    return np.rint((xy-center)*scale*[1,-1]+[x0+185,top+82]).astype(np.int32)


def backdrop(lane,result,speed):
    image=Image.new("RGB",(WIDTH,HEIGHT),"#0a1825")
    pen=ImageDraw.Draw(image)
    def label(x,y,txt,size,color="#e7eef5"):
        font=ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",size,index=2)
        pen.text((x,y),txt,font=font,fill=color,anchor="lm")
    label(20,32,lane["title"],26)
    model=lane.get("model","Fast-RUA  4B")
    label(535,32,f"{model}   /   Isaac Sim    ·    {speed} 倍速",18,"#9ab7c9")
    label(20,72,"横梁相机",18,"#8de9cf")
    label(608,72,"腕部相机",18,"#8de9cf")
    for x,text in [(20,"俯视轨迹   X / Y"),(414,"侧视轨迹   X / Z"),(808,"夹爪开度   /   mm")]:
        pen.rectangle((x,483,x+370,687),fill="#122838")
        label(x+12,505,text,17,"#c6d9ea")
    label(20,705,result["note"],16,"#a7c7de")
    return np.asarray(image)


def overlay(frame,value,x,y,sz=.54,color=(207,230,245)):
    cv2.putText(frame,value,(x,y),cv2.FONT_HERSHEY_DUPLEX,sz,color,1,cv2.LINE_AA)


def film(dest,state,face,i,lane,result,pos,width):
    last=max([lane.get("end_step",0),*(t["step"] for t in lane["turns"]),
              *(m.get("end",m["step"]) for m in lane["motions"])])
    limit=min(len(pos),max(60,last+28))
    speed=max(1,math.ceil(limit/200))
    stride=speed*2
    data=packets(state,face,i,stride)[:math.ceil(limit*3/stride)]
    page=backdrop(lane,result,speed)
    paths=[graph(pos[:limit,[0,1]],20,520,True),graph(pos[:limit,[0,2]],414,520,True),
           graph(np.column_stack([np.linspace(0,325,limit),width[:limit]]),808,520,False)]
    actions=[m for m in lane["motions"] if "actual" in m]
    cmd=["ffmpeg","-nostdin","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24",
         "-s",f"{WIDTH}x{HEIGHT}","-r","30","-i","-","-an","-c:v","libx264","-threads","4",
         "-preset","fast","-crf","17","-pix_fmt","yuv420p","-movflags","+faststart",str(dest)]
    with views.draw(face) as renderer,subprocess.Popen(cmd,stdin=subprocess.PIPE) as ff:
        for j,packet in enumerate(data):
            renderer.stdin.write(packet.tobytes())
            renderer.stdin.flush()
            rgb=np.frombuffer(renderer.stdout.read(424*480*4),"u1").reshape(480,424,4)[:,:,:3]
            k=min(limit-1,j*stride//3)
            frame=page.copy()
            for cam,shot in enumerate(np.split(rgb,2)):
                x=20+588*cam
                frame[92:416,x:x+572]=cv2.resize(shot,(572,324))
            overlay(frame,f"SIM  {k/20:05.2f} s",1003,39,.72)
            x,y,z=pos[k]
            overlay(frame,f"TCP    {x:+7.1f}   {y:+7.1f}   {z:+7.1f}  mm",724,77,.56)
            action=next((m["code"] for m in actions if m["step"]<=k<m["end"]),None)
            overlay(frame,action or ("end" if k>=last else "observe / replan"),22,456,.65,MINT)
            overlay(frame,f"{width[k]:5.1f}",1096,511,.58,GOLD)
            for g,pts in enumerate(paths):
                color=GOLD if g==2 else MINT
                cv2.polylines(frame,[pts],False,(51,80,97),2,cv2.LINE_AA)
                cv2.polylines(frame,[pts[:k+1]],False,color,2,cv2.LINE_AA)
                cv2.circle(frame,tuple(pts[0]),5,(224,236,244),1,cv2.LINE_AA)
                cv2.circle(frame,tuple(pts[k]),5,color,-1,cv2.LINE_AA)
            ff.stdin.write(frame.tobytes())
    if ff.returncode or renderer.returncode:
        raise RuntimeError("Could not render measured trajectory")
    return speed


def build(base,dest):
    dest.mkdir(parents=True,exist_ok=True)
    scores,position,width=motion_score.score(base)
    episode=json.loads((base/"episode.json").read_text())
    if episode.get("harness"):
        trace=next((base/"official").glob("*/cells.jsonl"))
        cells=[json.loads(line) for line in trace.read_text().splitlines()]
        for cell in cells:
            turn=episode["lanes"][0]["turns"][cell["turn"]-1]
            turn.setdefault("feedback",[]).append(cell["output"]+"\n"+(cell["error"] or ""))
        for name in ("result.json","cells.jsonl","transcript.json","prompt.md","events.jsonl"):
            shutil.copyfile(trace.parent/name,dest/name)
        shutil.copytree(trace.parent/"pictures",dest/"pictures",dirs_exist_ok=True)
    layout=json.loads((base/"scenes/layout.json").read_text())
    with np.load(base/"results.npz") as d:
        state={key:d[key] for key in ["arm","pose","comp"]}
    clips=[]
    for i,(lane,result) in enumerate(zip(episode["lanes"],scores,strict=True)):
        video=f"motion_{i+1:02d}.mp4"
        clips.append(video)
        result["speed"]=film(dest/video,state,layout["cases"][i]["face"],i,lane,result,
                             position[:,i],width[:,i])
        for turn in lane["turns"]:
            shutil.copyfile(base/turn["image"],dest/turn["image"])
        print(dest/video,flush=True)
    if len(clips)>1:
        playlist=base/"clips.txt"
        playlist.write_text("".join("file '"+str((dest/c).resolve()).replace("'","'\\''")+"'\n" for c in clips))
        subprocess.run(["ffmpeg","-v","error","-y","-f","concat","-safe","0","-i",str(playlist),
                        "-c","copy","-movflags","+faststart",str(dest/"overview.mp4")],check=True)
    for name in ("episode.json","scores.json"):
        shutil.copyfile(base/name,dest/name)
    template=Path(__file__).with_name("motions.html").read_text()
    payload=json.dumps(dict(episode=episode,scores=scores,clips=clips),ensure_ascii=False,allow_nan=False)
    (dest/"index.html").write_text(template.replace("@@DATA@@",payload.replace("<",r"\u003c")))
    print(dest/"index.html")


if __name__=="__main__":
    root=Path(sys.argv[1]).resolve()
    build(root,Path(sys.argv[2]) if len(sys.argv)>2 else root/"report")
