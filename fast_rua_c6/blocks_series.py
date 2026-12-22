"""Verify and publish a sequential C6 block sweep, optionally with the six prior cases."""
import argparse
import csv
from html import escape
import io
import json
import os
from pathlib import Path
from statistics import mean
import time

import numpy as np
from block_tasks import PROMPTS, ZONES, goal_of, starts
from blocks import assess
from blocks_report import movie

MODEL = "Fast-RUA-27B-RL DFlash2"
CHECKS = dict(grasp="双指提起",released="脱爪",stable="稳定",aligned="层间对齐",
              height="高度",supported="接触支撑",target="目标区域")


def read(p):
    return json.loads(p.read_text())


def recontacts(cubes,contacts):
    """Post-hoc diagnostic only. Each 60 Hz pose corresponds to four contact ticks."""
    def sustained(mask):
        return np.flatnonzero(np.convolve(mask,np.ones(60,dtype=int),"valid")==60)

    touches = []
    for k,color in enumerate(("黄","蓝")):
        h = contacts[:,k]
        arm = h[:,[0,1,4]].any(1)
        high = np.repeat(cubes[:,k,2]>.860,4)
        lifted = sustained(h[:,0]&h[:,1]&~h[:,2]&high)
        if not len(lifted):
            continue
        rests = sustained((h[:,2]|h[:,3])&~arm)
        rests = rests[rests>lifted[0]]
        if not len(rests):
            continue
        start = rests[0]+60
        ticks = np.flatnonzero(arm[start:])+start
        if len(ticks):
            parts = "、".join(name for i,name in [(0,"左指"),(1,"右指"),(4,"其他")]
                             if h[ticks,i].any())
            delta = np.linalg.norm(cubes[-1,k,:2]-cubes[start//4,k,:2])*1000
            touches.append(f"{parts}接触{color}块，位移 {delta:.2f} mm")
    return "。".join(touches)


def verify(folder,seed,text):
    goal = goal_of(text)
    ep = read(folder/"episode.json")
    lane, = ep["lanes"]
    score = read(folder/"score.json")
    record = read(folder/"result.json")
    assert ep["simulation_only"] and ep["seed"]==seed and ep["starts"]==starts(seed)
    assert ep["zones"]=={k:list(xy) for k,xy in ZONES.items()} and ep["side_m"]==.08
    assert (ep["control_hz"],ep["physics_hz"],ep["render_hz"])==(20,240,60)
    assert (ep["limit"],ep["max_turns"])==(2400,18)
    assert ep["model"]==score["model"]==record["settings"]["model"]==MODEL
    assert lane["task"]==score["task"]==record["instruction"]==text
    assert record["turns"]==len(lane["turns"]) and not record["errors"]
    if record["end"]=="gateway_error":
        raise RuntimeError(f"Transport error in {folder}")
    with np.load(folder/"results.npz") as sim:
        cubes,contacts = sim["cubes"][:,0],sim["contacts"]
        assert len(cubes)==3*(ep["limit"]+120) and np.isfinite(cubes).all()
        np.testing.assert_allclose(cubes[0,:,:2],ep["starts"],atol=1e-5)
        actual = assess(cubes,contacts,goal.top,goal)
        touch = recontacts(cubes,contacts)
        assert actual["ok"]==score["ok"]==record["success"] and actual["checks"]==score["checks"]
        alternate = ""
        if not actual["ok"]:
            for other in map(goal_of,PROMPTS):
                if assess(cubes,contacts,other.top,other)["ok"]:
                    alternate = other.key
                    break
    (yx,yy),(bx,by) = ep["starts"]
    return dict(seed=seed,goal=goal.key,task=text,kind="叠放" if goal.top else "分放",
                yellow_x_m=yx,yellow_y_m=yy,blue_x_m=bx,blue_y_m=by,
                ok=actual["ok"],failed_checks="、".join(CHECKS[k] for k,v in actual["checks"].items() if not v),
                alternate_goal=alternate,yellow_error_mm=actual["errors_mm"][0],blue_error_mm=actual["errors_mm"][1],
                session_s=record["seconds"],turns=record["turns"],steps=score["step"],end=record["end"],
                inference_s=round(sum(t["seconds"] for t in lane["turns"]),4),recontact=touch)


def summary(rows):
    n = len(rows)
    passed = sum(r["ok"] for r in rows)
    return dict(passed=passed,total=n,percent=round(100*passed/n,2) if n else None)


def publish(root,rows,count,previous):
    groups = {name:summary([r for r in rows if r["kind"]==name]) for name in ("叠放","分放")}
    by_goal = {text:summary([r for r in rows if r["task"]==text]) for text in PROMPTS}
    data = dict(model=MODEL,planned=count,overall=summary(rows),new=summary(rows[previous:]),
                by_kind=groups,by_goal=by_goal,mean_session_s=round(mean(r["session_s"] for r in rows),3),
                requests=sum(r["turns"] for r in rows),failed_seeds=[r["seed"] for r in rows if not r["ok"]])
    data["mean_request_s"] = round(sum(r["inference_s"] for r in rows)/max(1,data["requests"]),3)
    data["recontact_seeds"] = [r["seed"] for r in rows if r["recontact"]]
    def save(name,text):
        tmp = root/(name+".part")
        tmp.write_text(text)
        tmp.replace(root/name)
    save("summary.json",json.dumps(data,ensure_ascii=False,indent=2)+"\n")
    buf = io.StringIO()
    writer = csv.DictWriter(buf,fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    save("results.csv","\ufeff"+buf.getvalue())

    def rate(x):
        return f'{x["passed"]}/{x["total"]} · {x["percent"]:g}%' if x["total"] else "待测"
    cards = "".join(f'<div>{k}<b>{rate(v)}</b></div>' for k,v in
                    {"总体":data["overall"],**groups,"本轮新增":data["new"]}.items())
    goals = "".join(f'<tr><td>{k}</td><td>{rate(v)}</td></tr>' for k,v in by_goal.items())
    detail = []
    for r in rows:
        folder = r["folder"]
        verdict = "通过" if r["ok"] else "未通过 · "+r["failed_checks"]
        if r["alternate_goal"]:
            verdict += " · 实际符合 "+r["alternate_goal"]
        if r["recontact"]:
            verdict += "<br>"+r["recontact"]
        result = "pass" if r["ok"] else "fail"
        detail.append(f"""<tr class="{result}" data-kind="{r['kind']}" data-touch="{'touch' if r['recontact'] else ''}"><td>{r['seed']}</td>
<td>{escape(r['task'])}</td><td>{verdict}</td><td>{r['turns']}</td>
<td>{r['session_s']:.1f}</td><td>{r['yellow_error_mm']:.2f} / {r['blue_error_mm']:.2f}</td>
<td><a href="{folder}/replay.mp4">回放</a>　<a href="{folder}/initial.png">起点</a>　
<a href="{folder}/score.json">评分</a>　<a href="{folder}/transcript.json">对话</a></td></tr>""")
    save("index.html",f"""<!doctype html><html lang="zh-CN"><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fast-RUA 27B · 方块测试</title><style>
body{{background:#0b1826;color:#eaf4ff;font:16px/1.55 system-ui,sans-serif;margin:4vw auto;padding:0 4vw;max-width:1320px}}
small,a,.pass td:nth-child(3){{color:#83ead2}} .fail td:nth-child(3){{color:#ffa083}}
p,section div{{color:#bdccdc}}section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(205px,1fr));gap:10px}}
section div,select{{background:#162b3e;padding:12px;border-radius:6px}}b{{display:block;font-size:23px;color:#fff}}
table{{border-collapse:collapse;width:100%;text-align:left;font-variant-numeric:tabular-nums}}
td,th{{padding:9px 12px;border-bottom:1px solid #30465c}}th{{background:#162b3e}}
main{{overflow:auto}} main table{{min-width:980px}}select{{color:white;border:1px solid #416079}}
</style><small>ISAAC SIM　/　C6　/　H100 PCIe　/　DFlash2</small>
<h1>27B 双方块抓放　{len(rows)} / {count} 场</h1>
<section>{cards}</section><p>每个摆位执行一条指令，首次执行计分。沿用前 {previous} 场，新增 {max(0,len(rows)-previous)} 场。
每个方块均需被双指夹起，末两秒稳定脱爪并处于目标中心 8 mm 以内，叠放还需满足上下关系和接触支撑。</p>
<p>平均会话 {data["mean_session_s"]:.2f} 秒，单次推理 {data["mean_request_s"]:.2f} 秒，含 SSH 往返。
<a href="results.csv">逐场 CSV</a>　<a href="summary.json">汇总 JSON</a></p>
<table><thead><tr><th>指令</th><th>通过 / 已测</th></tr></thead><tbody>{goals}</tbody></table>
<h2>逐场记录</h2><p>共 {len(data["recontact_seeds"])} 场出现放下后再接触。方块被夹起，落下并脱离机械臂满 0.25 秒后再次碰到机械臂即作标注。
位移从首次满足脱离条件计至场景结束。这项复查不影响得分。</p>
<p>回放按仿真时间 3 倍速播放。落点误差依次为黄块和蓝块。　
<select aria-label="筛选" onchange="document.querySelectorAll('main tbody tr').forEach(r=>r.hidden=!!this.value && ![r.className,r.dataset.kind,r.dataset.touch].includes(this.value))">
<option value="">全部场景</option><option value="fail">仅未通过</option><option value="touch">放下后再接触</option><option>叠放</option><option>分放</option></select></p>
<main><table><thead><tr><th>种子</th><th>语言指令</th><th>结果</th><th>决策次数</th>
<th>会话 / 秒</th><th>误差 / mm</th><th>记录</th></tr></thead><tbody>{''.join(detail)}</tbody></table></main></html>""")
    print(len(rows),rate(data["overall"]),rows[-1]["seed"],rows[-1]["ok"],flush=True)


def main(args):
    root = args.out.resolve()
    root.mkdir(parents=True,exist_ok=True)
    rows = []
    previous = len(PROMPTS) if args.previous else 0
    for i in range(args.count):
        seed = args.seed+i
        text = PROMPTS[i%len(PROMPTS)]
        key = goal_of(text).key
        if i<previous:
            dest = args.previous.resolve()/("fast-rua-27b-rl-dflash2-"+key)
        else:
            name = f"{seed:04d}-{key}"
            src,dest = args.run.resolve()/name,root/name
            if not (dest/"transcript.json").exists() or not (dest/"replay.mp4").exists():
                deadline = time.monotonic()+args.wait
                while not (src/"score.json").exists() or not list(src.glob("official/*/result.json")):
                    if time.monotonic()>=deadline:
                        raise TimeoutError(src)
                    time.sleep(2)
                dest.mkdir(exist_ok=True)
                movie(src,dest)
        row = verify(dest,seed,text)
        row["folder"] = os.path.relpath(dest,root)
        rows.append(row)
        if (args.wait and i+1>=previous) or i+1==args.count:
            publish(root,rows,args.count,previous)
    assert len({(r["yellow_x_m"],r["yellow_y_m"],r["blue_x_m"],r["blue_y_m"]) for r in rows})==args.count


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--previous",type=Path,help="Published results of the first six cases")
    p.add_argument("--seed",type=int,default=42)
    p.add_argument("--count",type=int,default=100)
    p.add_argument("--wait",type=int,default=0,help="Seconds to wait for each live result")
    args = p.parse_args()
    if args.seed<0 or args.count<1 or (args.previous and args.count<len(PROMPTS)):
        p.error("Check the seed, scene count and previous results")
    main(args)
