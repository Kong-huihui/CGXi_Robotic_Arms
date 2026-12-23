"""Render the continuation log using only the Python standard library."""
from pathlib import Path
import json
import math

ROOT = Path(__file__).resolve().parent / 'run'
DEST = ROOT/'extension'

def read(path):
    return json.loads(path.read_text())

def chart(rows, best):
    values = [r['validation'] for r in rows]
    means = [v['normalized_mae'] for v in values]
    std = [v['std']['normalized_mae'] for v in values]
    high = math.ceil(100*(max(m+s for m,s in zip(means,std))+.001))/100
    low = max(0,math.floor(100*(min(m-s for m,s in zip(means,std))-.001))/100)
    def y(val): return 28+173*(high-val)/(high-low)
    def x(i): return 82+i*776/max(1,len(rows)-1)
    def points(data):
        return ' '.join(f'{a:.1f},{b:.1f}' for a,b in data)
    svg = '<svg viewBox="0 0 912 241" role="img" aria-label="多种子验证误差趋势。纵轴按当前数据范围缩放。">'
    for i in range(5):
        val=low+(high-low)*i/4
        svg+=f'<path d="M65 {y(val)}H886" stroke="#dce5ea"/><text x="54" y="{y(val)+4}" text-anchor="end">{val:.4f}</text>'
    highline = [(x(i),y(m+s)) for i,(m,s) in enumerate(zip(means,std))]
    lowline = [(x(i),y(m-s)) for i,(m,s) in enumerate(zip(means,std))]
    mid = [(x(i),y(m)) for i,m in enumerate(means)]
    svg+=f'<polygon points="{points(highline+lowline[::-1])}" fill="#d9eaf9"/><polyline fill="none" stroke="#236699" stroke-width="2.5" points="{points(mid)}"/>'
    for i,(a,b) in enumerate(mid):
        epoch=rows[i]['epoch']
        color = '#008064' if epoch==best else '#236699'
        svg+=f'<text x="{a}" y="224" text-anchor="middle">{epoch}</text><circle cx="{a}" cy="{b}" r="5" stroke="white" stroke-width="1.3" fill="{color}"><title>第 {epoch} 轮　{means[i]:.5f} ± {std[i]:.5f}</title></circle>'
    return svg+'</svg>'

def table(labels,lines):
    header=''.join(f'<th>{label}</th>' for label in labels)
    body=''.join('<tr'+(' class="hi"' if hi else '')+'>'+''.join(f'<td>{c}</td>' for c in cells)+'</tr>' for hi,cells in lines)
    return f'<div class="sheet"><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>'

def report():
    rows=read(DEST/'history.json')
    cfg=read(DEST/'config.json')
    best=min(rows,key=lambda r:r['validation']['normalized_mae'])
    a,b=rows[0]['validation'],best['validation']
    val=read(DEST/'reloaded.json') if (DEST/'reloaded.json').exists() else None
    summary=read(DEST/'summary.json') if (DEST/'summary.json').exists() else None
    status='已完成权重复核' if val else '正在复核' if summary else '训练中'
    title='右臂将奶娃放到蓝色贴纸上'
    intro=f'训练至第 {rows[-1]["epoch"]} 轮，累计 {rows[-1]["steps"]:,} 次更新。'
    if summary:
        intro+='连续四轮没有达到 1% 的改善阈值，已提前停止。' if summary['stop']=='patience' else '已达到 20 轮上限。'
    elif rows[-1]['stale']:
        intro+=f'连续 {rows[-1]["stale"]} 轮未达 1% 改善阈值。'
    delta=100*(1-b['normalized_mae']/a['normalized_mae'])
    html=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SmolVLA 续训记录</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f4f7fa;color:#172f47;font:15px/1.6 system-ui,"Noto Sans CJK SC",sans-serif;font-variant-numeric:tabular-nums}}
main{{max-width:1010px;margin:26px auto;padding:0 24px 30px}}header{{border-bottom:2px solid #194873}}b{{color:#08674f}}h1{{margin:5px 0;font-size:28px}}h2{{font-size:18px;margin:24px 0 8px}}
p{{margin:4px 0 12px;color:#425a71}}aside{{font-size:13px;color:#50647c;margin:8px 0}}section,.sheet{{border:1px solid #d9e2ed;border-radius:10px;background:white}}
section{{padding:16px 20px 10px}}svg{{display:block;width:100%;min-width:540px}}text{{font:13px system-ui;fill:#445a71}}table{{border-collapse:collapse;width:100%;white-space:nowrap}}
section,.sheet{{overflow:auto}}th,td{{padding:8px 15px;text-align:right}}th:first-child,td:first-child{{text-align:left}}th{{background:#e6eef7;color:#345672;font-size:13px}}
tbody tr+tr td{{border-top:1px solid #e6eaf1}}tr.hi{{background:#dff6ee;color:#075a47;font-weight:650}}a{{color:#145993}}
@media(max-width:620px){{main{{padding:0 12px 16px}}h1{{font-size:22px}}th,td{{padding:7px 10px}}}}
</style><main><header><b>CGXi　/　SmolVLA 续训　/　{status}</b><h1>{title}</h1><p>{intro}</p></header>
<h2>第 {best["epoch"]} 轮的综合误差最低</h2>
<section><b>归一化平均绝对误差　{a["normalized_mae"]:.5f} → {b["normalized_mae"]:.5f}　相对下降 {delta:.2f}%</b>
{chart(rows,best["epoch"])}
<aside>横轴为轮次。蓝线为 8 组固定噪声下的平均值，浅蓝区域为均值上下各一个标准差。纵轴按数据范围缩放。误差越低越好。</aside></section>
<h2>固定 160 个验证起点</h2>'''
    lines=[]
    for r in rows:
        v=r['validation']
        hi=r==best
        name=f'第 {r["epoch"]} 轮'+(' · 基线' if r['epoch']==6 else '')+(' · 最佳' if hi else '')
        lines.append((hi,[name,f'{r["steps"]:,}',f'{r["loss"]:.5f}',f'{v["joint_deg"]:.3f}',f'{v["gap_mm"]:.3f}',
            f'{v["normalized_mae"]:.5f} ± {v["std"]["normalized_mae"]:.5f}',f'{r["stale"]} / {cfg["patience"]}']))
    html+=table(['轮次','更新次数','训练损失','关节角 (°)','开度 (mm)','归一化误差 ± 标准差','早停计数'],lines)
    html+='<aside>每轮都用相同的 10 条验证轨迹和 8 组噪声。综合误差相对上次达到阈值时下降至少 1% 后，早停计数归零。改善不足 1% 仍可成为最佳权重。</aside>'
    if val:
        assert val['best_sha256']==best['sha256']
        d0,d1=read(ROOT/'formal/reloaded.json')['dense'],val['dense']
        assert d0['anchors']==d1['anchors']==3010 and d0['seed']==d1['seed']
        html+='<h2>重载最佳权重后逐帧复核</h2><p>在同一组验证轨迹的全部 3,010 帧上，按相同的单个随机种子比较第 6 轮与最佳轮。每种姿态各有两条轨迹。</p>'
        def compare(label,u,v,hi=False):
            return hi,[label]+[f'{u[k]:.3f} → {v[k]:.3f}' for k in ('joint_deg','gap_mm')]+[f'{u["normalized_mae"]:.5f} → {v["normalized_mae"]:.5f}']
        lines=[]
        for k,name in [('standing','站立'),('left_side','左侧躺'),('right_side','右侧躺'),('face_up','仰卧'),('face_down','俯卧')]:
            lines.append(compare(name,d0['by_pose'][k],d1['by_pose'][k]))
        lines.append(compare('全部姿态 · 50 步',d0['all'],d1['all'],True))
        lines.append(compare('全部姿态 · 前 10 步',d0['first_10'],d1['first_10']))
        html+=table(['第 6 轮 → 最佳轮','关节角 (°)','开度 (mm)','归一化误差'],lines)
    html+='''<aside>关节角和开度均为平均绝对误差。训练集 90 条，归一化仅使用训练集标准差。每个动作窗口预测接下来 50 步，剔除末端补齐的动作。验证集同时用于选模，未执行模型动作，不能据此推断抓取成功率。</aside>
<aside><a href="history.json">各轮明细</a>　<a href="config.json">续训设置</a>　<a href="../formal/report.html">前 6 轮单种子报告</a></aside></main></html>'''
    tmp=DEST/'report.part'
    tmp.write_text(html)
    tmp.replace(DEST/'report.html')

if __name__=='__main__': report()
