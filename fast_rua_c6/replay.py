"""Render synchronized views of two PhysX runs, 6x replay at 30 fps."""
import json
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from simulator import CASES
import views

WIDTH, HEIGHT = 1600, 1060
STRIDE = 12                 # 60 Hz state history -> 6x at 30 fps
MODES = ("direct","refined")
LABELS = {"direct":"模型选点直接投影", "refined":"RGB 校正位置，保留模型朝向",
          "orientation":"RGB 校正位置和朝向"}


def canvas(scores, modes):
    out = Image.new("RGB",(WIDTH,HEIGHT),"#0b1623")
    draw = ImageDraw.Draw(out)
    def label(x,y,text,size,color="#eef5fa",bold=False):
        weight = "Bold" if bold else "Regular"
        font = ImageFont.truetype(f"/usr/share/fonts/opentype/noto/NotoSansCJK-{weight}.ttc",size,index=2)
        draw.text((x,y),text,font=font,fill=color,anchor="lm")
    label(26,36,"Fast-RUA  4B     /     C6  奶龙抓放",30,bold=True)
    label(598,38,"Isaac Sim   ·   双视角 RGB   ·   20 Hz 指令   ·   240 Hz 物理步进   ·   6 倍速",20,"#b4c6d8")
    for i,mode in enumerate(modes):
        x = 168 + i*716
        label(x,89,LABELS[mode],24,"#7eead8" if i else "#a0ceff",True)
        label(x+459,91,"横梁局部     /     右腕局部",17,"#b4c6d8")
    for j,c in enumerate(CASES):
        y = 122+j*230
        label(24,y+25,f"0{j+1}",27,"#98b2cd",True)
        label(24,y+76,("仰卧" if c["face"]=="up" else "俯卧")+
              ("  头左" if c["head"]=="left" else "  头右"),20)
        label(24,y+111,f'{c["edge_deg"]:+d}°',19,"#9cbbd6")
        for i,mode in enumerate(modes):
            s = scores[mode][j]
            if "error" in s:
                text = "未生成可执行路径"
            else:
                text = "落纸" if s["placed"] else ("未落纸" if s["held"] else "未夹起")
                text += f'     最高抬升 {s["highest_mm"]:.1f} mm      最终距纸心 {s["final_error_mm"]:.1f} mm'
                if s.get("unexpected"):
                    text += "     有额外接触"
            label(168+i*716, y+201, text,17,"#87e8c3" if s["placed"] else "#ffb395")
    return np.asarray(out)


def render_run(folder, dest, modes=MODES):
    scores = {mode: json.loads((folder/mode/"scores.json").read_text()) for mode in modes}
    backdrop = canvas(scores,modes)
    states = {}
    frames = 0
    for mode in modes:
        with np.load(folder/mode/"results.npz") as result:
            for j,c in enumerate(CASES):
                pose = result["pose"][:,j]
                free = 0.
                tail = []
                for v in np.clip((pose[:,2]-.847)/.021,0,1):
                    free = min(v,free-np.expm1(-1/3)*(v-free))
                    tail.append(free)
                s = slice(None,None,STRIDE)
                mats = views.matrices(c["face"],result["arm"][s,j],pose[s],result["comp"][s,j],np.array(tail)[s])
                states[mode,j] = mats
                frames = max(frames,len(mats))
    writers = {name:views.draw(name) for name in ["up","down"]}
    cmd = ["ffmpeg","-nostdin","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24",
           "-s",f"{WIDTH}x{HEIGHT}","-r","30","-i","-","-c:v","libx264","-threads","5",
           "-preset","fast","-crf","17","-pix_fmt","yuv420p","-movflags","+faststart",str(dest)]
    try:
        with subprocess.Popen(cmd,stdin=subprocess.PIPE) as video:
            for k in range(frames):
                page = backdrop.copy()
                cv2.putText(page, f"{k*STRIDE/60:5.1f} s", (1410,48),
                            cv2.FONT_HERSHEY_DUPLEX, .85,(222,241,252),1,cv2.LINE_AA)
                for i,mode in enumerate(modes):
                    for j,c in enumerate(CASES):
                        samples = states[mode,j]
                        writer = writers[c["face"]]
                        writer.stdin.write(samples[min(len(samples)-1,k)].tobytes())
                        writer.stdin.flush()
                        buf = writer.stdout.read(424*480*4)
                        rgb = np.frombuffer(buf,'u1').reshape(480,424,4)[:,:,:3]
                        x,y = 168+716*i,122+230*j
                        page[y:y+180,x:x+408] = cv2.resize(rgb[40:160,50:322],(408,180))
                        page[y:y+180,x+412:x+700] = rgb[260:440,72:360]
                video.stdin.write(page.tobytes())
        if video.returncode:
            raise RuntimeError("Video encoding failed")
    finally:
        for writer in writers.values():
            writer.stdin.close()
            writer.wait()


if __name__=="__main__":
    base = Path(sys.argv[1]).resolve()
    if sys.argv[2:]==["--orientation"]:
        render_run(base,base/"orientation.mp4",("refined","orientation"))
    else:
        render_run(base,base/"compare.mp4")
