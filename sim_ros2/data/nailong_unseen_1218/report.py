from pathlib import Path
import json, csv, math
import numpy as np
layout=json.loads(Path('layout.json').read_text())
sets=[json.loads(Path(f'trial{n}/summary.json').read_text()) for n in [1,2]]
old=list(csv.DictReader(Path('../c6_nailong_20261217/simulation/beam_camera_100/poses.csv').open()))
valid=json.loads(Path('../c6_nailong_20261217/gr00t/data/validation/meta/source_ids.json').read_text())
def circles():
    out=''
    for row in old:
        col='#e29632' if int(row['id']) in valid else '#a7b9c6'
        out+=f'<circle cx="{float(row["dx_mm"])+40}" cy="{160-float(row["inward_mm"])}" r="1.6" fill="{col}"/>'
    for row in layout['cases']:
        x=row['dx_mm']+40;y=160-row['inward_mm']
        out+=f'<circle cx="{x}" cy="{y}" r="4.5" fill="#067b70"/><text x="{x}" y="{y+1.8}" font-size="5.4" fill="white" text-anchor="middle">{row["id"]}</text>'
    return out
def flag(r):
    if not r["unexpected"]:return '未记录'
    c=r['unexpected']
    return ('连杆' if 'Swing' in c[3] else '夹爪外壳' if 'Housing' in c[3] else '指垫接触非目标部位')+f' · {c[0]/240:.1f} s'
cases=sets[0]+sets[1]
count=lambda key:sum(r[key] for r in cases)
err=[r['final_xy_error_mm'] for r in cases]
rms=[]
with open('validation.csv','w') as f:
    z=np.load('val16077.npz')
    assert z['ids'].tolist()==valid
    e=np.abs(z['truth']-z['pred'])
    writer=csv.writer(f);writer.writerow(['scene','joint_mae_deg','jaw_mae_mm','joint_p95_deg','jaw_p95_mm'])
    for i,row in enumerate(e):
        writer.writerow([valid[i],row[:,:6].mean(),row[:,6].mean(),np.percentile(row[:,:6],95),np.percentile(row[:,6],95)])
print(count('held'),count('center_on_paper_and_released'),count('within_5mm_2deg'),np.mean(err),np.median(err),max(err))
with open('combined.csv','w') as f:
    w=csv.DictWriter(f,fieldnames=['seed',*cases[0].keys()]);w.writeheader()
    for seed,rows in zip([42,99],sets):
        for r in rows:w.writerow(dict(seed=seed,**r))
html=f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>奶龙新位置抓放验证</title>
<style>
body{{margin:0;background:#f1f5f6;color:#14324a;font:16px/1.65 system-ui,sans-serif}}main{{max-width:1120px;margin:32px auto;padding:0 18px}}
h1,h2,p{{margin:.45em 0}}header{{font-weight:bold;letter-spacing:.08em;color:#006c60}}section{{background:white;border-radius:14px;padding:22px;margin-top:20px;overflow:auto}} .counts{{display:flex;flex-wrap:wrap;gap:2em}}strong{{display:block;color:#006c60;font-size:28px}}.layout{{display:grid;grid-template-columns:minmax(140px,1fr) minmax(300px,3fr);gap:20px}}svg{{height:275px;width:100%}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap}}td,th{{padding:8px 9px;text-align:left;border-bottom:1px solid #e6ebed}}th{{color:#4c6575;font-size:14px}}a{{color:#006c60}}video{{width:100%;display:block;border-radius:9px}}.videos{{display:grid;grid-template-columns:1fr 1fr;gap:15px}}.note{{color:#4c6575;font-size:14px}}@media(max-width:760px){{.videos,.layout{{grid-template-columns:1fr}}.counts{{gap:12px}}}}
</style><main>
<header>CGxi C6　/　GR00T N1.7　/　CHECKPOINT 16077</header>
<h1>奶龙抓放 · 未见位置闭环验证</h1>
<p>Isaac Sim 5.1　·　4 个位置，每个位置用两个随机种子各跑一次　·　2026-12-18</p>
<section class="counts"><div>夹持离桌<strong>{count('held')} / 8</strong></div><div>释放后中心在纸内<strong>{count('center_on_paper_and_released')} / 8</strong></div><div>落点和角度达标<strong>{count('within_5mm_2deg')} / 8</strong></div><div>落纸成功时平均偏差<strong>{np.mean([r['final_xy_error_mm'] for r in cases if r['center_on_paper_and_released']]):.1f} mm</strong></div></section>
<section><h2>位置 04 的夹持不稳定</h2><p>第 1 轮落点距中心 35.0 mm，第 2 轮未形成双指夹持，最终偏差 549.0 mm。两轮最先记录的非预期接触均发生在右侧连杆。全部 8 次平面误差的中位数为 11.1 mm，含失败样本的均值为 81.5 mm。</p><p class="note">第 2 轮曾在记录第 960 步后中断。已使用相同场景与种子从头重跑，统计仅包含完整运行。</p></section><section class="layout"><svg viewBox="-8 -8 96 176"><rect width="80" height="160" stroke="#9aabb5" fill="#f7f9fa"/>{circles()}</svg><div><h2>改动奶龙位置，保持工位和起始姿态</h2>
<p>图中灰点为训练集，橙点为验证集，绿色编号为本次新位置。下边缘对应原起点深度，向上为桌面内侧。横向范围 ±40 mm，纵向向内 0–160 mm。</p>
<table><tr><th>编号</th><th>朝向</th><th>横向 mm</th><th>向内 mm</th><th>距原 100 点最近 mm</th></tr>"""
for c in layout['cases']:
    face='仰卧' if c['face']=='up' else '俯卧'
    head='左' if c['head']=='left' else '右'
    html+=f"""<tr><td>{c['id']}</td><td>{face} · 头{head} {c['edge_deg']:+}°</td><td>{c['dx_mm']:+}</td><td>{c['inward_mm']}</td><td>{min(c['nearest_mm'].values()):.2f}</td></tr>"""
html+='</table></div></section><section><h2>双视角回放 · 4 倍速</h2><div class="videos">'
for j,seed in enumerate([42,99],1):
    html+=f'<div>第 {j} 轮　·　随机种子 {seed}<video preload="metadata" controls muted src="trial{j}/closed_loop_4x.mp4"></video></div>'
html+='</div></section><section><h2>逐次测量</h2><table><tr><th>轮次 / 位置</th><th>最大抬升</th><th>中心误差</th><th>姿态变化</th><th>释放入纸</th><th>5 mm / 2°</th><th>首次非预期接触</th></tr>'
for j,rows in enumerate(sets,1):
    for r in rows:
        i=r['id']
        html+=f"""<tr><td><a href="trial{j}/case{i}.mp4">{j} / 0{i}</a></td><td>{r['max_lift_mm']:.1f} mm</td><td>{r['final_xy_error_mm']:.1f} mm</td><td>{r['final_rotation_deg']:.1f}°</td><td>{'是' if r['center_on_paper_and_released'] else '否'}</td><td>{'达标' if r['within_5mm_2deg'] else '未达标'}</td><td>{flag(r)}</td></tr>"""
html+="""
</table><p class="note">编号可打开单次回放。双指接触并离桌至少 15 mm、持续至少 0.25 秒记为夹持离桌。释放入纸要求最终玩偶中心位于 155 × 190 mm 白纸内、与桌面接触且已脱离指垫，不要求全身轮廓在纸内。精度项另外要求平面误差 ≤5 mm 且相对初始朝向的三维旋转变化 ≤2°。接触异常另列，精度项不代表原规划验收的全部条件。</p>
<p><a href="combined.csv">闭环明细 CSV</a>　<a href="validation.csv">原 10 条开环验证 CSV</a>　<a href="layout.json">场景参数</a></p></section>
<section><h2>评测方法</h2><p>本机 PhysX 以 240 Hz 步进。按照训练时的 USD 几何用 OpenGL 渲染横梁和右腕 RGB，缩放并补边至 256 × 256。H100 端输入双视角 RGB、六轴关节角、开度与固定指令。每次执行 16 个 20 Hz 动作后再次观测。共 1,444 步，末段取 4 步，之后保持末指令观察 6 秒。仿真等推理返回后再步进。没有输入深度、玩偶位置或示范动作。</p>
<p>开环使用预留的 10 条示范，每 16 步重新读取示范状态，覆盖 14,440 个动作。六轴平均绝对误差 0.136°，开度平均绝对误差 0.406 mm。闭环则用模型自身动作形成后续观测。本次仅评估区域内位置插值，未测试真机。</p></section></main></html>"""
Path('report.html').write_text(html)

