"""Build portable replay from the actual Isaac rigid-body transforms (60 Hz)."""
from functools import lru_cache
import html
import json
from pathlib import Path
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image,ImageDraw,ImageFont
import blocks_vision as v
from block_tasks import write_stage

INK = "#102236"
LIGHT = "#edf5fa"
MUTED = "#9fb6c9"
ACCENT = "#70e7c5"
COLORS = ("#ffdb37","#5a9cff")


@lru_cache(None)
def font(size):
    return ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",size,index=2)


def shot(proc,packet):
    proc.stdin.write(packet.tobytes())
    proc.stdin.flush()
    raw = proc.stdout.read(2*528*896*4)
    return np.frombuffer(raw,"u1").reshape(2,528,896,4)[:,:,:,:3]


def movie(base,dest):
    row = json.loads((base/"score.json").read_text())
    episode = json.loads((base/"episode.json").read_text())
    marked = "zones" in episode
    if marked:
        write_stage(dest/"table.usda",episode["starts"])
    lane = episode["lanes"][0]
    with np.load(base/"results.npz") as data:
        cubes = data["cubes"][:,0]
        arms = data["arm"][:,0]
        states = data["state"][:,0]
    # Retain two seconds of settling after the last motion and omit the rest of the idle tail.
    n = min(len(cubes),max(300,3*row["step"]+121))
    indices = np.arange(0,n,6)
    packets,_ = v.packets(arms[indices],cubes[indices],review=True,marked=marked)
    stages = [m for m in lane["motions"] if "actual" in m]
    model = row["model"] if row["model"]!="RGB-D reference" else "RGB-D 参考轨迹"
    heights = 1000*cubes[indices,:,2]-840
    paths = [[(907+int(326*k/len(indices)),int(531-z*.55)) for k,z in enumerate(values)] for values in heights.T]
    page = Image.new("RGB",(1280,720),"#091623")
    pen = ImageDraw.Draw(page)
    def label(x,y,text,size,color=LIGHT):
        pen.text((x,y),text,font=font(size),fill=color,anchor="lm")
    title = row["task"]
    size = 31
    while size>13 and font(size).getlength(title)>835:
        size -= 1
    label(28,43,title,size)
    label(896,41,model,22,ACCENT)
    label(28,100,"观察视角",18,MUTED)
    label(157,100,"C6    /    ISAAC SIM    ·    80 mm    ·    3 倍速回放",16,MUTED)
    label(896,100,"腕部相机",18,MUTED)
    pen.rectangle((896,366,1250,614),fill=INK)
    label(910,389,"相对桌面的抬升高度  /  mm",17)
    for h in (0,80,160):
        y=531-int(h*.55)
        pen.line((907,y,1234,y),fill="#35475c")
        label(909,y-12,str(h),12,MUTED)
    for j,color in enumerate(COLORS):
        x=913+j*165
        pen.rectangle((x,569,x+14,583),fill=color)
        label(x+23,576,["黄","蓝"][j],16)
    label(30,659,"SIM",16,MUTED)
    label(897,660,"夹爪开度",18,MUTED)
    actions = {"goto":"移动","gripper":"调整夹爪","home":"回位","wait":"保持","arc":"圆弧运动"}
    cmd=["ffmpeg","-nostdin","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24",
         "-s","1280x720","-r","30","-i","-","-an","-c:v","libx264","-threads","4","-crf","17",
         "-preset","fast","-pix_fmt","yuv420p","-movflags","+faststart",str(dest/"replay.mp4")]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as enc,v.draw(marked=marked) as proc:
        for k,(idx,packet) in enumerate(zip(indices,packets)):
            review,wrist = shot(proc,packet)
            frame = page.copy()
            frame.paste(Image.fromarray(review).resize((830,490)),(28,126))
            frame.paste(Image.fromarray(wrist).resize((354,209)),(896,126))
            pen = ImageDraw.Draw(frame)
            for j,color in enumerate(COLORS):
                pen.line(paths[j][:k+1],fill=color,width=3)
                x,y = paths[j][k]
                pen.ellipse((x-4,y-4,x+4,y+4),fill=color)
                label(969+j*165,576,f"{heights[k,j]:.1f}",19,color)
            step = idx/3
            current = next((m for m in stages if m["step"]<=step<m["end"]),None)
            label(80,657,f"{step/20:05.1f} s",22)
            label(212,659,actions[current["name"]] if current else "静置观察",19)
            label(1012,658,f"{states[idx,-1]:.1f} mm",22)
            pen.line((360,659,854,659),fill=INK,width=5)
            pen.line((360,659,360+int(494*(k+1)/len(indices)),659),fill=ACCENT,width=5)
            if not k:
                frame.save(dest/"start.jpg",quality=93)
            enc.stdin.write(frame.tobytes())
        frame.save(dest/"end.jpg",quality=94)
        for _ in range(25):
            enc.stdin.write(frame.tobytes())
        proc.stdin.close()
    if enc.returncode or proc.returncode:
        raise RuntimeError("Replay failed")
    for name in ("score.json","episode.json","contacts.json","initial.png","results.npz"):
        shutil.copyfile(base/name,dest/name)
    if (base/"official").exists():
        trace=next((base/"official").glob("*/cells.jsonl")).parent
        for name in ("cells.jsonl","prompt.md","result.json","transcript.json"):
            shutil.copyfile(trace/name,dest/name)
        shutil.copytree(trace/"pictures",dest/"pictures",dirs_exist_ok=True)
        for turn in lane["turns"]:
            shutil.copyfile(base/turn["image"],dest/turn["image"])
    print(dest/"replay.mp4",row["ok"],row["note"],flush=True)


def report(out):
    sections = []
    marked = False
    totals = {}
    comparisons = {}
    history = "".join(f'<a href="{folder}/index.html">{title}</a>'
                      for folder,title in (("first-run","第一轮 · 顶面定位"),("second-run","第二轮 · 双面定位"),
                                           ("third-run","第三轮 · 夹爪指令时机说明"),
                                           ("fourth-run","第四轮 · 坐标格式示例"))
                      if (out/folder/"index.html").is_file())
    def case_order(p):
        name = p.parent.name
        for prefix in ("split-", "stack-"):
            if prefix in name:
                return ("reference" in name,prefix+name.split(prefix)[1],name)
        return ("reference" in name,"",name)
    for case in sorted(out.glob("*/score.json"),key=case_order):
        d = case.parent
        score = json.loads(case.read_text())
        label = "通过" if score["ok"] else "未通过"
        model = score["model"] if score["model"]!="RGB-D reference" else "RGB-D 参考轨迹"
        count = totals.setdefault(model,[0,0])
        count[0] += int(score["ok"])
        count[1] += 1
        group = html.escape(model,quote=True)
        goal = "stack" if score["top"] else "split"
        checks = {"grasp":"双指夹起","aligned":"中心对齐","height":"叠放高度",
                  "supported":"接触支撑","released":"完全松爪","stable":"稳定性"}
        checks["target"] = "目标区域"
        missing = [checks[key] for key,v in score["checks"].items() if not v]
        verdict = "未通过项目有" + "、".join(missing) if missing else "物理检查均通过"
        def link(name,text):
            return f'<a href="{d.name}/{name}">{text}</a>'
        trace = inputs = ""
        if (d/"cells.jsonl").exists():
            inputs = link("transcript.json","完整模型输入与输出")
            if not score["step"]:
                verdict = "模型未执行有效运动。" + verdict
            cells = [json.loads(line) for line in (d/"cells.jsonl").read_text().splitlines()]
            for c in cells:
                feedback = c["output"]+(c["error"] or "")
                trace += f'<details><summary>第 {c["turn"]} 轮 · 第 {c["step_before"]} 步</summary><pre>{html.escape(c["code"])}</pre><pre>{html.escape(feedback)}</pre></details>'
        held = f"双指持物离桌最长 {score['pickup_s']:.2f} 秒"
        if "zones" in score:
            marked = True
            episode = json.loads((d/"episode.json").read_text())
            row = comparisons.setdefault((episode["seed"],score["task"]),{})
            row[model] = f'<a class="{"ok" if score["ok"] else "fail"}" href="{d.name}/replay.mp4">{label} ▷</a>'
            inputs += link("table.usda","场景")
            held = f"种子 {episode['seed']} · 黄块夹起 {score['held_s'][0]:.2f} 秒，蓝块夹起 {score['held_s'][1]:.2f} 秒"
            if (d/"result.json").is_file():
                run = json.loads((d/"result.json").read_text())
                held += f" · {run['turns']} 轮 · 会话耗时 {run['seconds']:.1f} 秒"
                turns = episode["lanes"][0]["turns"]
                if turns:
                    held += f" · 平均每次推理 {np.mean([t['seconds'] for t in turns]):.2f} 秒"
        sections.append(f"""<article data-source="{group}" data-goal="{goal}"><div>{model}<strong class="{'ok' if score['ok'] else 'fail'}">{label}</strong></div>
        <h2>{html.escape(score['task'])}</h2>
        <video playsinline controls muted preload="none" poster="{d.name}/end.jpg" src="{d.name}/replay.mp4"></video>
        <p>{verdict}。{held}。{score['note']}。</p>
        <nav>{link("initial.png","初始双视角")}{link("replay.mp4","回放")}{link("score.json","评分")}{link("episode.json","动作记录")}{inputs}</nav>{trace}</article>""")
    heading = "随机起点 · 叠放与分放" if marked else "根据颜色指令叠放硬方块"
    filters = ""
    if marked:
        summary = "　 · 　".join(f"{m}　{n}/{k} 通过" for m,(n,k) in totals.items())
        options = "".join(f'<option>{html.escape(m)}</option>' for m in totals)
        columns = "".join(f"<th>{html.escape(m)}</th>" for m in totals)
        table = []
        for (seed, task), by_model in sorted(comparisons.items()):
            cells = "".join(f'<td>{by_model.get(m,"—")}</td>' for m in totals)
            table.append(f"<tr><td>{seed}</td><td>{html.escape(task)}</td>{cells}</tr>")
        speed = ""
        if (out/"speed_27b.json").is_file():
            bench = json.loads((out/"speed_27b.json").read_text())
            old,fast,replay = (bench[k] for k in ("transformers","vllm","fixed_input"))
            speed = f"""<h2>27B 推理测速 · 单张 H100 PCIe</h2>
<p>回放相同的 {replay['requests']} 次输入，平均每次从 {old['mean_s']:.2f} 秒降到
{replay['mean_s']:.2f} 秒，约快 {old['mean_s']/replay['mean_s']:.1f} 倍。
独立执行六组任务，平均整轮从 {old['mean_session_s']:.1f} 秒降到 {fast['mean_session_s']:.1f} 秒。</p>
<p>基线按服务器端计时，加速版含 SSH 往返。均不含服务启动。<a href="speed_27b.json">查看逐次耗时和缓存统计</a></p>"""
        filters = f"""{speed}<h2>{summary}</h2>
<p>点击表中结果查看回放。每行使用同一摆位和指令。会话耗时包含推理和仿真等待，视频按仿真时间以 3 倍速播放。</p>
<div class="matrix"><table><thead><tr><th>种子</th><th>指令</th>{columns}</tr></thead>
<tbody>{''.join(table)}</tbody></table></div>
<nav id="filters">
<label>任务 <select id="goal"><option value="">全部</option><option value="stack">叠放</option><option value="split">分放</option></select></label>
<label>执行方式 <select id="source"><option value="">全部</option>{options}</select></label>
<label>封面 <select id="frame"><option value="end">结束</option><option value="start">起点</option></select></label>
</nav>""" + """
<script>
document.querySelector('#filters').onchange = () => {
  const value = key => document.getElementById(key).value;
  for (const a of document.querySelectorAll('article')) {
    a.hidden = ['goal','source'].some(k => value(k) && a.dataset[k] !== value(k));
    const video = a.querySelector('video');
    if (a.hidden) video.pause();
    const poster = new URL(value('frame')+'.jpg',video.src).href;
    if (video.poster !== poster) {video.poster=poster; video.load();}
  }
};
</script>"""
    details = ("绿色 A 区和紫色 B 区固定。两块均需夹起，松爪后各自距指定中心不超过 8 毫米。叠放要求指定顺序、两块水平偏差不超过 8 毫米、高差 80 ± 2 毫米。分放要求两块分别由桌面支撑。末两秒均需保持稳定。"
               if marked else "叠放要求夹起指定方块，松爪后由另一块支撑，中心高差约 80 毫米，水平偏差不超过 8 毫米，最后两秒保持稳定。")
    (out/"index.html").write_text("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>刚性方块搬运 · Isaac Sim</title>
<style>body{background:#091623;color:#ecf5fa;margin:auto;padding:4vw;max-width:1550px;font:16px/1.65 system-ui,sans-serif}
small{color:#8ce6d0;letter-spacing:.18em}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(560px,100%),1fr));gap:25px}
p{color:#b7cada}article{border-top:1px solid #456177;padding:20px 0}h2{font-size:22px;margin:8px 0 16px}video{width:100%}
nav{display:flex;gap:18px;flex-wrap:wrap;margin-bottom:20px}a,.ok{color:#83ead2}.fail{color:#ffb369}strong{float:right}
select{background:#102236;border:1px solid #456177;padding:6px 12px;color:#edf5fa;border-radius:4px;font:inherit}
.matrix{overflow:auto;margin:12px 0 24px}table{border-collapse:collapse;width:100%;white-space:nowrap}
td,th{text-align:left;border-bottom:1px solid #294055;padding:8px 12px}th{background:#102236;color:#b7cada}
summary{cursor:pointer}details{border-top:1px solid #294055;padding:6px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;color:#bdd6eb}</style>
<small>ISAAC SIM　 /　 C6　 /　 80 mm</small><h1>"""+heading+"""</h1>
<p>两块均为 8 厘米刚体。海报为动作结束后的画面，点击播放可从起点查看。左侧为回放观察视角，右侧为腕部相机。模型使用横梁和腕部画面。</p>
<p>参考轨迹按任务和视觉测量值生成。Fast-RUA 根据指令、视觉测量值和抓放标定参数自主编写动作。"""+details+"""</p>
""" + filters + (f"<nav>{history}</nav>" if history else "") + "<main>"+"".join(sections)+"</main></html>")
    print(out/"index.html")


if __name__=="__main__":
    base = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2]).resolve() if len(sys.argv)>2 else base/"report"
    v.build()
    for case in base.glob("*/score.json"):
        row = json.loads(case.read_text())
        name = row["model"].lower().replace(" ","-")+"-"+case.parent.name
        dest = out/name
        dest.mkdir(parents=True,exist_ok=True)
        movie(case.parent,dest)
    report(out)
