"""Build a self-contained offline training report from recorded metrics."""
from pathlib import Path
import json
import math
from html import escape

OUT = Path(__file__).resolve().parent / 'run'
FOLDER = OUT / 'formal'

def read(name):
    return json.loads((FOLDER/name).read_text())

def plot(history, field, name, unit, color):
    vals = [row['validation'][field] for row in history]
    ceiling = math.ceil(max(vals)*1.24*10)/10
    def y(v): return 175-v*147/ceiling
    points = [(51+68*i,y(v)) for i,v in enumerate(vals)]
    svg = f'<svg viewBox="0 0 432 212" role="img" aria-label="{escape(name)}"><title>{escape(name)}</title>'
    for v in (0,ceiling/2,ceiling):
        svg += f'<path d="M40 {y(v)}H413" stroke="#dde3e9"/><text x="32" y="{y(v)+4}" text-anchor="end">{v:g}</text>'
    for i in range(6):
        svg += f'<text x="{51+68*i}" y="197" text-anchor="middle">{i+1}</text>'
    xy = ' '.join(f'{x:.1f},{yy:.1f}' for x,yy in points)
    svg += f'<polyline fill="none" stroke="{color}" stroke-width="2.4" points="{xy}"/>'
    for v,(x,yy) in zip(vals,points):
        svg += f'<circle cx="{x}" cy="{yy}" r="4.5" fill="{color}"/><text x="{x}" y="{yy-12}" text-anchor="middle" class="val">{v:.2f}</text>'
    return f'<section><h3>{name} <small>{unit} · 横轴为轮次</small></h3>{svg}</svg></section>'

def main():
    rows, cfg = read('history.json'), read('config.json')
    pilot = json.loads((OUT/'pilot/summary.json').read_text())
    assert pilot['validation_ids']==cfg['validation_ids'] and pilot['base_sha256']==cfg['base_sha256']
    best = min(rows,key=lambda r:r['validation']['normalized_mae'])
    dense = read('reloaded.json') if (FOLDER/'reloaded.json').is_file() else None
    if dense:
        assert dense['best_sha256']==best['best_sha256']
    status = '训练及重载复核完成' if dense else '训练记录'
    html = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SmolVLA 右臂训练记录</title>
<style>
*{{box-sizing:border-box}}body{{background:#f3f6fa;color:#192c41;font:15px/1.6 system-ui,"Noto Sans CJK SC",sans-serif;margin:0;font-variant-numeric:tabular-nums}}
main{{max-width:1000px;margin:30px auto 60px;padding:0 20px}}h1{{font-size:29px;margin:5px 0 4px;letter-spacing:-.02em}}
h2{{font-size:19px;margin:24px 0 9px}}h3{{font-size:16px;margin:0 0 4px}}p{{margin:6px 0 14px;color:#445870}}
small,aside{{font-size:13px;color:#4b637f;font-weight:450}}header{{border-bottom:2px solid #183e66;padding-bottom:7px}}
label{{color:#126959;font-size:14px;font-weight:650}}section,.table{{background:white;border:1px solid #dce4ec;border-radius:10px}}
section{{padding:16px}}.grid{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:16px}}
.table{{overflow:auto}}table{{width:100%;border-collapse:collapse;white-space:nowrap}}td,th{{padding:8px 16px;text-align:right}}th{{font-size:13px;background:#e6eef7;color:#3e5770}}
td:first-child,th:first-child{{text-align:left}}tr+tr td{{border-top:1px solid #e2e9f0}}tr.hi{{background:#def4ed;color:#075545;font-weight:650}}
svg{{width:100%;display:block}}text{{fill:#53697d;font-size:12px}}text.val{{fill:#213b52;font-weight:600}}aside{{margin-top:10px}}
@media(max-width:660px){{.grid{{grid-template-columns:1fr}}h1{{font-size:23px}}main{{padding:0 12px}}th,td{{padding:7px 10px}}}}
</style><main><header><label>CGXi　/　SmolVLA　/　{status}</label>
<h1>右臂将奶娃放到蓝色贴纸上</h1>
<p>已完成 {len(rows)} / 6 轮，共 {rows[-1]["steps"]:,} 次更新。90 条训练，10 条验证。每轮用两路原图核对固定 160 个起点，按归一化平均绝对误差选择权重。</p>
</header><h2>同一批验证起点的动作误差</h2>
<div class="table"><table><thead><tr><th>训练阶段</th><th>更新次数</th><th>本轮训练损失</th><th>关节角 (°)</th><th>开度 (mm)</th><th>归一化误差</th></tr></thead><tbody>'''
    def line(title, steps, loss, m, hi=False):
        return f'<tr class="{"hi" if hi else ""}"><td>{title}</td><td>{steps:,}</td><td>{loss}</td><td>{m["joint_deg"]:.3f}</td><td>{m["gap_mm"]:.3f}</td><td>{m["normalized_mae"]:.4f}</td></tr>'
    html += line('短训对照',pilot['updates'],'—',pilot['after'])
    for r in rows:
        chosen = r is best
        title = f'第 {r["epoch"]} 轮'+(' · 最佳' if chosen else '')
        html += line(title,r['steps'],f'{r["loss"]:.5f}',r['validation'],chosen)
    html += '</tbody></table></div><div class="grid">'
    html += plot(rows,'joint_deg','关节角平均绝对误差','度','#2167ab')
    html += plot(rows,'gap_mm','夹爪开度平均绝对误差','毫米','#138673')+'</div>'
    if dense:
        m = dense['dense']
        html += f'<h2>第 {best["epoch"]} 轮权重重载后逐帧复核</h2><p>在相同的 10 条验证轨迹上逐帧预测，共 {m["anchors"]:,} 个起点。每种姿态只有两条示范。此处采样密度和随机种子与上表不同。</p>'
        html += '<div class="table"><table><tr><th>验证范围</th><th>有效动作数</th><th>关节角 (°)</th><th>开度 (mm)</th><th>归一化误差</th></tr>'
        def metric(label,stat):
            return f'<tr><td>{label}</td><td>{stat["valid_predictions"]:,}</td><td>{stat["joint_deg"]:.3f}</td><td>{stat["gap_mm"]:.3f}</td><td>{stat["normalized_mae"]:.4f}</td></tr>'
        for k,label in zip(['standing','left_side','right_side','face_up','face_down'],['站立','左侧躺','右侧躺','仰卧','俯卧']):
            html += metric(label,m['by_pose'][k])
        html += metric('全部姿态 · 未来 50 步',m['all'])+metric('全部姿态 · 前 10 步',m['first_10'])+'</table></div>'
    html += '''<aside>预测窗口长 50 步，20 Hz 下对应 2.5 秒。相邻窗口有重叠，去除末端补齐的动作。归一化误差按训练集标准差计算，六个关节和一个开度各占 1/7。验证使用示范中的图像和状态，未执行模型动作，不能据此推算抓取成功率。</aside></main></html>'''
    tmp = FOLDER/'report.part'
    tmp.write_text(html)
    tmp.replace(FOLDER/'report.html')

if __name__=='__main__': main()
