"""Create a directly comparable before/after position map, trial table and audit."""
import json
from pathlib import Path
import subprocess

from positions import TRAIN, TEST, load_extra
from report import ROOT, OLD, OUT, read, checked, score_text, sha


def scatter(side, starts, trials):
    def xy(x, y):
        return 48 + (x+200)*3.45, 262 - (y+305)*3.45

    def label(x, y, text):
        return f'<text x="{x}" y="{y}" text-anchor="middle" fill="#547078" font-size="12">{text}</text>'

    title = "左侧躺" if side else "直立"
    svg = [f'<svg viewBox="0 0 420 297" role="img" aria-label="{title}起点分布">']
    for x in range(-200,-99,20):
        u = xy(x,0)[0]
        svg.extend([f'<path d="M{u} 20 V262" stroke="#dfe8eb"/>', label(u,280,x)])
    for y in range(-300,-239,10):
        v = xy(0,y)[1]
        svg.extend([f'<path d="M48 {v} H393" stroke="#dfe8eb"/>', label(22,v+4,y)])
    for r in starts:
        if r["side"] != side: continue
        x,y = r["x_mm"],r["y_mm"]
        u,v = xy(x,y)
        color = "#00866c" if r["episode"] in TRAIN else "#789ab1"
        svg.append(f'<circle cx="{u}" cy="{v}" r="5.5" fill="{color}"><title>示范 {r["episode"]}　{x}, {y}</title></circle>')
    for idx,t in trials.items():
        if t["expanded"]["side"] != side: continue
        x,y = [round(1000*z) for z in t["expanded"]["start"]]
        u,v = xy(x,y)
        color = "#bb5421" if idx in TEST else "#253d59"
        svg.append(f'<path d="M{u} {v-6}l6 6 -6 6 -6 -6Z" stroke-width="2.5" fill="white" stroke="{color}"><title>测试 {idx}　{x}, {y}</title></path>')
    svg.append('</svg>')
    return f'<div><b>{title}　共 {sum(v["side"]==side for v in starts)} 条示范</b>{"".join(svg)}</div>'


def compare():
    baseline = ROOT / "results"
    train = read(OUT/"training.json")
    cfg = train["config"]
    ref = read(baseline/"training.json")["config"]
    updates = read(OUT/"updates.json")
    assert cfg["parent_sha256"] == ref["parent_sha256"] == sha(OLD/"pretrained_model/model.safetensors")
    assert train["log"][-1]["steps"] == cfg["steps"] and len(train["log"]) == cfg["epochs"]
    assert len(train["gradient_norms"]) == 22 and min(train["gradient_norms"].values())>0
    assert all(s["relative_l2"]>0 for s in updates["sections"].values())
    for filename, h in updates["sha256"].items():
        assert sha(OUT/filename) == h
    demo_checks = [load_extra(ROOT,i)[0] for i in TRAIN]
    assert set(cfg["train_ids"]) == set(ref["train_ids"]) | set(TRAIN)
    assert cfg["frames"] == ref["frames"] + sum(m["steps"] for m in demo_checks)
    starts = cfg["starts"]
    assert {r["episode"] for r in starts} == set(cfg["train_ids"])
    occupied = {(r["x_mm"],r["y_mm"]) for r in starts}
    trials, rows = {}, []
    previous = [16,17,18,19,25]
    for i in [*previous,*TEST]:
        row = {"reference":checked(baseline,i), "expanded":checked(OUT,i)}
        if i in previous:
            row["frozen"] = checked(OLD,i)
        item = row["expanded"]
        assert i not in cfg["train_ids"] and i in cfg["held_out"]
        assert all(r["start"]==item["start"] and r["side"]==item["side"] for r in row.values())
        x,y = [round(1000*z) for z in item["start"]]
        assert (x,y) not in occupied
        if i in TEST:
            assert (x,y,item["side"]) == TEST[i]
        trials[i] = row
        name = ("新增" if i in TEST else "原有") + ("侧躺" if item["side"] else "直立")
        cells = []
        for key in ("frozen","reference","expanded"):
            if key not in row:
                cells.append("<td>未测</td>")
            else:
                cls = "ok" if row[key]["success"] else "miss"
                cells.append(f'<td class="{cls}">{score_text(row[key])}</td>')
        rows.append(f'<tr><td>{name}　({x}, {y})</td>{"".join(cells)}</tr>')
    movie = OUT/"test/episode_25/fixed.mp4"
    probe = json.loads(subprocess.check_output(["/usr/bin/ffprobe","-v","error","-select_streams","v:0",
                              "-show_entries","stream=nb_frames,r_frame_rate","-of","json",str(movie)]))
    stream = probe["streams"][0]
    assert int(stream["nb_frames"]) == trials[25]["expanded"]["steps"] and stream["r_frame_rate"]=="20/1"
    shared = trials[25]["expanded"]["joint_contact_s"]
    instant = shared[len(shared)//2] if shared else min(20.,(int(stream["nb_frames"])-1)/20.)
    subprocess.run(["/usr/bin/ffmpeg","-v","error","-y","-ss",str(instant),"-i",str(movie),
                    "-frames:v","1","-q:v","2",str(movie.with_suffix(".jpg"))],check=True)
    scores = {group:{k: sum(int(trials[i][k]["success"]) for i in ids)
                    for k in ("reference","expanded")}
              for group,ids in [("original",previous),("additional",TEST),("all",trials)]}
    stages = {k: {step: sum(bool(row[k][step]) for row in trials.values())
                  for step in ("left_carry", "handoff", "success")} for k in ("reference","expanded")}
    stages_text = "".join(f'<tr><td>{label}</td><td>{stages[k]["left_carry"]}/9</td>'
                        f'<td>{stages[k]["handoff"]}/9</td><td>{stages[k]["success"]}/9</td></tr>'
                        for k,label in (("reference","21 条示范"),("expanded","33 条示范")))
    metrics = {k:read(folder/"metrics.json") for k,folder in
               (("frozen",OLD),("reference",baseline),("expanded",OUT))}
    assert all(m["validation_ids"] == [16,17,18,19] for m in metrics.values())
    results = dict(config=cfg, added_demonstrations=demo_checks, updates=updates, tests=trials,
                   metrics=metrics, counts=scores, stages=stages, model_sha256=updates["sha256"]["pretrained_model/model.safetensors"])
    (OUT/"summary.json").write_text(json.dumps(results,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    metric_rows = []
    for field, label in (("joint_mae_deg","关节角 (°)"),("gap_mae_mm","夹爪开度 (mm)")):
        values = "".join(f'<td>{m["temporal_ensemble"][field]:.4f}</td>' for m in metrics.values())
        metric_rows.append(f'<tr><td>{label}</td>{values}</tr>')
    diagnostic = ""
    if all((run/"initial_actions.json").exists() for run in (baseline,OUT)):
        # This comparison deliberately uses the new training images, outside the trial counts.
        values = []
        for run in (baseline, OUT):
            starts_data = read(run/"initial_actions.json")
            if not set(TRAIN).issubset(starts_data["ids"]):
                break
            estimate = starts_data["prediction"][starts_data["gain"].index(1.)]
            errs = [abs(estimate[j][1] - starts_data["target"][j][1])
                    for j,i in enumerate(starts_data["ids"]) if i in TRAIN and TRAIN[i][2]]
            values.append(sum(errs)/len(errs))
        if len(values) == 2:
            diagnostic = (f'<p>单独检查 8 条新增侧躺示范。只看每条轨迹的首帧，预测 2 秒后左腕 J6 的平均绝对误差，'
                          f'扩充前为 {values[0]:.2f}°，扩充后为 {values[1]:.2f}°。这些样本已用于扩充组训练，未计入闭环测试。</p>')
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>CGXi · 不同起点下的 ACT 双臂交接</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f6f5;color:#16343e;font:16px/1.65 system-ui,sans-serif;font-variant-numeric:tabular-nums}}
main{{max-width:1010px;padding:34px 18px;margin:auto}}section{{background:white;border:1px solid #d5e0de;border-radius:10px;padding:22px 25px;margin:18px 0}}
h1,h2{{margin:.2em 0}}h1{{font-size:30px}}h2{{font-size:20px}}p,small{{color:#516871}}b,a,.ok{{color:#006c5c}}.miss{{color:#ad4e22}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:20px}}svg,video{{width:100%;display:block}}video{{margin:14px 0;border-radius:6px}}
table{{width:100%;border-collapse:collapse;text-align:right}}th,td{{border-bottom:1px solid #e4eceb;padding:9px 6px}}th{{font-weight:500;color:#587079}}th:first-child,td:first-child{{text-align:left}}
@media(max-width:700px){{.grid{{display:block}}th,td{{font-size:12px;padding:6px 2px}}section{{padding:11px}}h1{{font-size:23px}}main{{padding:16px 9px}}}}
</style><main><b>CGXi　/　Isaac Sim　·　LeRobot ACT</b>
<h1>更换玩偶起点后的双臂交接</h1>
<p>4 个新增起点各测一次。21 条示范的视觉微调模型通过 {scores["additional"]["reference"]}/4，扩充到 {len(starts)} 条后通过 {scores["additional"]["expanded"]}/4。原有 5 个起点分别通过 {scores["original"]["reference"]}/5 和 {scores["original"]["expanded"]}/5。样本有限，尚不能估计任意起点的成功率。</p>
<section><h2>起点分布</h2>
<p><span style="color:#547e99">● 原有示范</span>　<b>● 新增示范</b>　<span style="color:#253d59">◇ 原有测试</span>　<span class="miss">◇ 新增测试</span></p>
<div class="grid">{scatter(False,starts,trials)}{scatter(True,starts,trials)}</div>
<small>横轴为 X，纵轴为 Y，单位毫米。位置取身体中心在桌面上的投影。悬停查看具体坐标。所有测试坐标都与训练坐标分开。</small></section>
<section><h2>闭环测试</h2>
<table><thead><tr><th>视觉微调组</th><th>左臂提起</th><th>完成交接</th><th>全部通过</th></tr></thead><tbody>{stages_text}</tbody></table>
<p>以下列出每个位置的结果。落点误差仅在完成交接并直立放稳后计算。</p>
<table><thead><tr><th>姿态与位置 (mm)</th><th>原始冻结视觉</th><th>视觉微调 · 21 条</th><th>视觉微调 · {len(starts)} 条</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
<p>通过要求左臂提起超过 90 mm，双爪共同夹持至少两个采样点，右臂独立搬运，再松开并直立放稳。落点与固定目标 (205, −272) mm 的距离须小于 5 mm。每一格是独立仿真结果。</p>
<video controls playsinline preload="metadata" poster="test/episode_25/fixed.jpg" src="test/episode_25/fixed.mp4"></video>
<small>扩充后模型在原左侧躺起点 (−148, −272) mm 的实测录像。控制点 20 Hz，物理仿真 240 Hz，夹力 20%。</small></section>
<section><h2>离线平均绝对误差</h2>
<table><thead><tr><th>4 条直立验证轨迹</th><th>原始冻结视觉</th><th>视觉微调 · 21 条</th><th>视觉微调 · {len(starts)} 条</th></tr></thead><tbody>{"".join(metric_rows)}</tbody></table>
<p>使用时间集成后的预测动作。两组微调均从相同的第 60 轮模型开始，训练 {cfg["epochs"]} 轮。扩充组有 {cfg["frames"]:,} 个样本，{cfg["steps"]:,} 次梯度更新，训练循环耗时 {train["log"][-1]["seconds"]:.1f} 秒。两组每轮样本数不同。</p>
{diagnostic}<p>模型仅接收三路 RGB 及关节与夹爪状态。ResNet-18 卷积层、视觉投影层与动作策略均参与更新。归一化统计量固定。实验只覆盖直立和左侧躺，未测试真机。</p>
<a href="summary.json">完整数据</a>　<a href="updates.json">逐层权重核验</a>　<a href="training.json">训练日志</a>　<a href="pretrained_model/model.safetensors">权重文件</a></section></main></html>"""
    (OUT/"report.html").write_text(page)
    print("VERIFIED",scores,"model",results["model_sha256"])
