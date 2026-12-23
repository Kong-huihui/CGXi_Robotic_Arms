"""Collect comparable PhysX runs and their original records into an offline report."""
import argparse
import html
import json
from pathlib import Path
import shutil

import numpy as np

from simulator import longest


def read(base):
    data = json.loads((base/"episode.json").read_text())
    lane, = data["lanes"]
    record = next((base/"official").glob("*/result.json"))
    run = json.loads(record.read_text())
    if run["errors"] or run["end"] == "error":
        raise ValueError("Incomplete run")
    score, = json.loads((base/"scores.json").read_text())
    with np.load(base/"results.npz") as f:
        a = f["log"][:,0,:]
        held = longest((a[:,2]>=15)&(a[:,5]>0)&(a[:,4]==0))
        layout = json.loads((base/"scenes/layout.json").read_text())
        case, = layout["cases"]
        final = a[-1,:2]+[case["x_mm"],case["y_mm"]]
        row = dict(model=data["model"],passed=score["ok"],turns=run["turns"],end=run["end"],
                   actions=score["executed"],rejected=score["rejected"],step=run["step"],
                   previews_rejected=sum("error" in m and "dry_run=True" in m["code"] for m in lane["motions"]),
                   wall_s=run["seconds"],
                   peak_mm=round(float(a[:,2].max()),1),held_s=held/20,
                   distance_mm=round(float(np.linalg.norm(final-layout["goal_mm"])),1),
                   target_error_xy_mm=(final-layout["goal_mm"]).round(1).tolist(),
                   note=score["note"],calls=run["robot_calls"])
    controls = (layout,lane["task"],data["limit"],data["max_turns"],run["settings"]["images_max"],
                run["settings"]["max_tokens"],run["settings"]["sent"],(record.parent/"prompt.md").read_text())
    return controls,row


def compare(left,right,dest):
    controls,a = read(left)
    other,b = read(right)
    if controls != other:
        raise ValueError("Different scene, task, prompt or generation settings")
    with np.load(left/"start.npz") as first,np.load(right/"start.npz") as second:
        for key in ("arms","state","plush","comp"):
            np.testing.assert_allclose(first[key],second[key],atol=1e-5,rtol=0)
    dest.mkdir(exist_ok=True,parents=True)
    panels = []
    for base,row,name in ((left,a,"4b"),(right,b,"27b")):
        shutil.copytree(base/"report",dest/name,dirs_exist_ok=True)
        if not (dest/name/"motion_01.mp4").stat().st_size:
            raise ValueError("Empty video")
        ok = row["passed"]
        status = "通过" if ok else "未通过" if ok is False else "已记录"
        panels.append(f"""<section>
        <h2>{html.escape(row['model'])} <span class="{'good' if ok else 'bad'}">{status}</span></h2>
        <video src="{name}/motion_01.mp4" muted playsinline preload="auto" controls></video>
        <p>{html.escape(row['note'])}</p>
        <p>{row['turns']} 轮推理　·　{row['actions']} 个实际动作　·　{row['step']} 个控制步</p>
        <p>{row['rejected']-row['previews_rejected']} 次执行请求未通过，另有 {row['previews_rejected']} 次试算不可达。整次耗时 {row['wall_s']/60:.1f} 分钟。</p>
        <a href="{name}/index.html">逐轮查看动作、反馈和相机画面 ↗</a></section>""")
    (dest/"metrics.json").write_text(json.dumps([a,b],ensure_ascii=False,indent=2))
    page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fast-RUA · C6 仿真对照</title>
<style>
body{background:#091620;color:#e5eef5;max-width:1550px;margin:auto;padding:3vw;font:16px/1.65 system-ui,sans-serif}
header,p{color:#adc2d2}header{letter-spacing:.12em}h1{font-size:clamp(22px,3vw,42px);margin:.5em 0 0}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(510px,100%),1fr));gap:3vw}
section{border-top:1px solid #476171;padding-bottom:24px}h2{font-size:20px}
video{width:100%;display:block;background:#132532}a,.good{color:#89e7cf}.bad{color:#ffbf93}
span{float:right}footer{border-top:1px solid #476171}
</style><header>FAST-RUA　 /　 C6　 /　 ISAAC SIM</header>
<h1>相同起点下的自主抓放</h1>
<p>用头部夹取橙色玩偶，目视确认夹稳后转移到白纸。每款模型运行一次。视频按各自标注的倍速回放，仿真时间不含推理等待。</p>
<main>"""+"".join(panels)+f"""</main><footer>
<p>两次均为 {controls[3]} 轮、{controls[2]} 步上限。控制频率 20 Hz，物理步进 240 Hz。模型通过官方多轮会话自主编写 Python，使用 SAM 3 和双相机测量。C6 负责单个动作的逆解与插值。</p>
<p>物理验收要求双指持物离桌至少 0.25 秒，抬升至少 15 毫米。结束时玩偶中心需在纸张边界内，落桌且脱离夹爪。抓取部位和视觉确认过程需结合逐轮记录复查。</p>
<a href="metrics.json">查看指标数据 ↗</a></footer></html>"""
    (dest/"index.html").write_text(page)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    for name in ("left","right","dest"):
        parser.add_argument(name,type=Path)
    args = parser.parse_args()
    compare(args.left,args.right,args.dest)
