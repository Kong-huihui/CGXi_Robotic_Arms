"""Verify simulator measurements and compare both policies at the same five starts."""
import hashlib
import os
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent / "side_training"
sys.path.insert(0, str(BASE))
from episodes import summarize

EXTENDED = os.getenv("VISION_RUN") == "expanded"
OUT = ROOT / ("expanded" if EXTENDED else "results")
OLD = BASE / "results"


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked(run, i):
    folder = run / "test" / f"episode_{i:02d}"
    info = read(folder / "episode.json")
    assert info["episode"] == i and info["split"] == "test"
    assert (info["fps"], info["physics_hz"], info["grip_percent"]) == (20, 240, 20)
    with np.load(folder / "signals.npz") as s:
        assert len(s["pose"]) == info["steps"]
        assert s["prediction"].shape == (info["steps"], 14) and np.isfinite(s["prediction"]).all()
        assert np.allclose(s["time_s"], np.arange(len(s["pose"]))/20)
        task = SimpleNamespace(**info)
        if not info["side"] and i >= 20:
            task.episode = 0
        score = summarize(task, s["pose"], s["touch"], s["final"], s["final_gap"])
        score["episode"] = i
        assert all(info[k] == v for k,v in score.items())
    return score


def score_text(r):
    if r["success"]:
        return f'通过 · {r["placement_error_mm"]:.2f} mm'
    if not r["left_carry"]: return "未提起"
    if not r["handoff"]: return "未完成交接"
    if not (r["upright"] and r["release"]): return "未直立放稳"
    return f'落点超差 · {r["placement_error_mm"]:.2f} mm'


def main():
    train = read(OUT / "training.json")
    cfg = train["config"]
    audit = read(OUT / "updates.json")
    assert cfg["parent_sha256"] == sha(OLD / "pretrained_model/model.safetensors")
    assert train["log"][-1]["steps"] == cfg["steps"]
    assert [r["epoch"] for r in train["log"]] == list(range(1, cfg["epochs"]+1))
    assert len(train["gradient_norms"]) == 22 and min(train["gradient_norms"].values()) > 0
    for filename, expected in audit["sha256"].items():
        assert sha(OUT / filename) == expected
    model_hash = audit["sha256"]["pretrained_model/model.safetensors"]
    tests = {}
    rows = ""
    for i in (25, 16, 17, 18, 19):
        assert i not in cfg["train_ids"]
        before, after = checked(OLD,i), checked(OUT,i)
        assert all(before[k] == after[k] for k in ("start","goal","initial_axis"))
        tests[i] = {"old": before, "new": after}
        x, y = np.rint(np.array(after["start"])*1000).astype(int)
        label = "左侧躺" if after["side"] else "直立"
        rows += (f'<tr><td>{label}　({x}, {y})</td><td>{score_text(before)}</td>'
                 f'<td>{score_text(after)}</td><td>{after["shared_steps"]}</td></tr>')
    movie = OUT / "test/episode_25/fixed.mp4"
    raw = subprocess.check_output(["/usr/bin/ffprobe","-v","error","-select_streams","v:0",
                                   "-show_entries","stream=nb_frames,r_frame_rate","-of","json",str(movie)])
    clip = json.loads(raw)["streams"][0]
    assert int(clip["nb_frames"]) == tests[25]["new"]["steps"] and clip["r_frame_rate"] == "20/1"
    old, new = read(OLD / "metrics.json"), read(OUT / "metrics.json")
    assert old["validation_ids"] == new["validation_ids"] == [16,17,18,19]
    counts = {k: sum(t[k]["success"] for t in tests.values()) for k in ("old", "new")}
    data = dict(model_sha256=model_hash, config=cfg, updates=audit, metrics={"old":old,"new":new},
                tests=tests, passed=counts)
    (OUT / "summary.json").write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)+"\n")
    metrics = ""
    for key, label in [("joint_mae_deg", "关节平均绝对误差 (°)"), ("gap_mae_mm", "夹爪开度平均绝对误差 (mm)")]:
        a,b = [m["temporal_ensemble"][key] for m in [old,new]]
        metrics += f'<tr><td>{label}</td><td>{a:.4f}</td><td>{b:.4f}</td></tr>'
    sections = audit["sections"]
    updated = sum(s["changed"] for k,s in sections.items() if k not in ("projection", "policy"))
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>CGXi · ACT 视觉联合微调</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#eff4f4;color:#1c3640;font:16px/1.65 system-ui,sans-serif;font-variant-numeric:tabular-nums}}
main{{margin:auto;max-width:950px;padding:32px 18px}}h1,h2{{margin:.25em 0}}h1{{font-size:30px}}h2{{font-size:20px}}
section{{padding:20px 24px;background:white;border:1px solid #d6e0df;border-radius:12px;margin:18px 0}}
b,a{{color:#00695b}}small,p{{color:#4f626d}}video{{display:block;width:100%;border-radius:8px;margin:14px 0}}
table{{width:100%;border-collapse:collapse}}th,td{{padding:9px 4px;text-align:right;border-bottom:1px solid #e1eae9}}
td:first-child,th:first-child{{text-align:left}}th{{font-weight:500;font-size:14px;color:#526971}}
@media(max-width:680px){{section{{padding:10px}}th,td{{font-size:12px}}h1{{font-size:24px}}}}
</style>
<main><b>CGXi　/　双臂毛绒玩偶交接　·　Isaac Sim</b>
<h1>ACT 视觉联合微调</h1>
<p>原模型通过 {counts["old"]}/5 次，新模型通过 {counts["new"]}/5 次。每个起点各测一次，尚不能推断其他朝向或真机的成功率。</p>
<section><h2>闭环抓取、交接与放置</h2>
<video src="test/episode_25/fixed.mp4" controls playsinline preload="metadata"></video>
<small>新模型的左侧躺测试，固定观察机位。输入来自顶部和双腕相机，以及实测的关节角和开度。控制点 20 Hz，物理步进 240 Hz，夹力 20%。</small>
<table><thead><tr><th>姿态与起点 (mm)</th><th>原模型</th><th>新模型</th><th>新模型双爪共同夹持点数</th></tr></thead><tbody>{rows}</tbody></table>
<p>双爪在提起 90 mm 以上时需共同夹持至少两个采样点。右臂独立搬运后，玩偶要直立、松开并放稳。落点误差须小于 5 mm。</p></section>
<section><h2>离线动作预测</h2>
<p>对 4 条直立验证轨迹做时间集成后统计。侧躺起点只做闭环测试。</p>
<table><thead><tr><th>指标</th><th>原模型</th><th>新模型</th></tr></thead><tbody>{metrics}</tbody></table></section>
<section><h2>训练与权重核验</h2>
<p>以第 {cfg["parent_epochs"]} 轮权重为起点，使用相同的 16 条直立和 5 条左侧躺示范，联合微调 {cfg["epochs"]} 轮，共更新 {cfg["steps"]:,} 次。训练循环耗时 {train["log"][-1]["seconds"]:.1f} 秒。每批重新计算图像特征，随机调整亮度，幅度不超过 1.5%。</p>
<p>ResNet-18 卷积层共 {cfg["vision_parameters"]:,} 个参数，其中 {updated:,} 个与原模型数值不同。20 个卷积权重张量及视觉投影层的权重和偏置均有梯度并已更新。归一化统计量保持固定。</p>
<a href="training.json">训练日志</a>　<a href="updates.json">逐层权重变化</a>　<a href="summary.json">对照数据</a>　<a href="pretrained_model/model.safetensors">新权重</a></section></main></html>"""
    (OUT / "report.html").write_text(page)
    print("VERIFIED", counts, "model", model_hash, "changed", updated)

if __name__ == "__main__":
    if EXTENDED:
        from comparison import compare
        compare()
    else:
        main()
