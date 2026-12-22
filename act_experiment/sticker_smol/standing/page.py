"""Offline, self-contained HTML report with relative links to the three-up replays."""
import json
from sim_results import ZH
KEYS=['parent','control','mixed']
TITLES=['续训前','普通续训','站立纠偏']
SPLITS={'train':'训练抽样','validation':'原留出','fresh':'新增测试'}
CASES={'height':'高度纠偏','lateral':'水平纠偏','early':'提前合爪后重开','delay':'到位后延迟合爪'}
def table(cols,rows):
    return '<div class="sheet"><table><thead><tr>'+''.join('<th>'+c+'</th>' for c in cols)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{v}</td>' for v in r)+'</tr>' for r in rows)+'</tbody></table></div>'

def render(data,manifest):
    stats=data['summary']
    rows=data['rows']
    def rate(g,k):
        r=stats[g][k]
        return f"{r['placed']}/{r['n']}"
    def metric(g,k):
        d=stats[g][k]
        return f"{rate(g,k)}　<small>严格 {d['success']}</small>"
    def flag(v):
        return '<b>放稳</b>' if v['placed'] else '拦截' if v['blocked'] else v['label']
    def fmt(x):return '未达到' if x is None else f'{x:.1f}'
    trials=[]
    for r in rows:
        i=r['id']
        title=f"{i:03}　{ZH[r['kind']]} · {SPLITS[r['group']]}"
        body=[]
        for label,k in zip(TITLES,KEYS):
            d=r[k]
            body.append([label,flag(d),f"{d['lift_mm']:.1f}",f"{d['center_error_mm']:.1f}"])
        extra=''
        if r['kind']=='standing':
            vals=[r[k]['diagnosis'] for k in KEYS]
            extra='<p>实测开度首次降至 45 毫米时，相对头部中心的高度偏差依次为 '+'、'.join(fmt(d['z_mm']) for d in vals)+' 毫米。</p>'
            extra+='<p>最小开度（毫米）</p>'+table(['模型','完整预测','选用目标','物理反馈'],
                [[name,fmt(d.get('forecast_min_mm')),fmt(d.get('target_min_mm')),fmt(d['min_gap_mm'])]
                 for name,d in zip(TITLES,vals)])
            for name,d in zip(TITLES,vals):
                if not d.get('closure_timeline'):continue
                extra+='<details><summary>'+name+' · 每次预测的首次闭爪与对应时刻目标</summary>'
                extra+=table(['观察 s','预计闭爪 s','预测 mm','选用 mm'],
                    [[v['observed_s'],v['due_s'],v['forecast_mm'],v['target_mm']] for v in d['closure_timeline']])+'</details>'
        trials.append(dict(title=title,clip=f'clips/episode_{i:03}.mp4',
                 details=table(['模型','结果','抬升 mm','终点偏差 mm'],body)+extra))
    for m in manifest['rows']:
        i=m['id']
        title=f"{i:03}　{CASES[m['scenario']]} · 训练示范"
        x,y,z=m['actual_offset_mm']
        txt=f"""<p>起点沿用第 {m['source_id']:03} 号训练示范。专家在 {m['takeover']/20:.2f} 秒接管。接管前的动作不用于监督。</p>
        <p>接管时夹爪开度 {m['gap_at_takeover']:.1f} 毫米，抓取点相对头部的水平偏差 {(x*x+y*y)**.5:.1f} 毫米，高度偏差 {z:.1f} 毫米。</p>
        <p>专家抬升 {m['lift_mm']:.1f} 毫米，放稳后距贴纸中心 {m['center_error_mm']:.1f} 毫米。</p>"""
        trials.append(dict(title=title,clip=f'clips/expert_{i:03}.mp4',details=txt))
    h="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CGXi · 站立抓取对照</title><style>
*{box-sizing:border-box}body{margin:0;background:#f2f5f8;color:#173650;font:15px/1.65 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1100px;padding:26px 20px;margin:auto}h1{font-size:29px;margin:4px 0}h2{font-size:20px;margin:21px 0 8px}
b{color:#006951}p,aside,small{color:#435f75;margin:6px 0}aside{font-size:14px}
.sheet{overflow:auto;background:white;border:1px solid #d8e2eb;border-radius:10px}
table{width:100%;text-align:right;white-space:nowrap;border-collapse:collapse}
td,th{padding:7px 11px}tr+tr{border-top:1px solid #e4ebf2}td:first-child,th:first-child{text-align:left}
th{background:#e4edf5;font-size:13px;color:#33536e}button,a{color:#155e9d}button{border:none;background:transparent;cursor:pointer;font:inherit}button:hover{text-decoration:underline}
#viewer{display:grid;grid-template-columns:1.1fr 1fr;align-items:start;gap:17px}video{width:100%;border-radius:8px;display:block;background:#09233a}
select{width:100%;padding:7px;border-radius:6px;border:1px solid #9cb3c7;color:#0a5487;font:inherit;margin-bottom:10px}
#details td,#details th{font-size:13px;padding:6px}
@media(max-width:850px){#viewer{grid-template-columns:1fr}main{padding:15px 10px}h1{font-size:22px}}
</style><main><b>CGXi　/　Isaac Sim　/　SmolVLA</b><h1>站立抓取的高度和闭爪时机</h1>"""
    h+=f"""<p>新增 8 个站立位置，续训前、普通续训、加入站立纠偏后的自主放稳次数分别为 <b>{rate('fresh','parent')}、{rate('fresh','control')}、{rate('fresh','mixed')}</b>。每个位置每版只运行一次。</p>
    <h2>自主执行结果</h2><aside>主数字为放稳次数及样本数，旁边为严格通过次数。原有 20 个起点包含 10 个训练起点和 10 个原留出起点。各行有重叠，不能相加。</aside>"""
    labels=[('fresh','新增站立测试'),('oldstanding','原有站立'),('standing','全部站立'),('lying','原有躺姿'),('validation','原留出全部姿态'),('train','训练抽样全部姿态'),('matched','原有 20 个起点')]
    h+=table(['起点分组']+TITLES,[[s]+[metric(g,k) for k in KEYS] for g,s in labels])
    h+='<h2>对照回放</h2><aside>自主测试视频从上到下为续训前、普通续训、站立纠偏。每排左为顶部相机，右为腕部相机。下拉菜单另有 50 条专家示范。</aside>'
    h+='<div id="viewer"><video id="player" controls playsinline preload="metadata" src="'+trials[0]['clip']+'"></video><div><select id="choose" aria-label="选择试验">' + ''.join(f'<option value="{i}">{v["title"]}</option>' for i,v in enumerate(trials))+'</select><div id="details"></div><a id="direct">单独打开视频</a>'
    h+=f"""<h2>本轮训练</h2><p>沿用 18 个站立训练位置，补充 20 条高度纠偏、10 条水平纠偏、10 条提前合爪后重开、10 条到位后延迟合爪。共 {manifest['supervised']:,} 个接管后的专家动作。</p>
    <p>从相同权重各更新 600 次。每批 16 个窗口中，10 个来自原始训练集，2 个来自上一轮纠偏。余下 4 个按相同位置配对，普通续训使用原始站立示范，纠偏版使用新增示范。相机、姿态提示和控制参数一致。</p></div></div>"""
    h+='<h2>新增站立位置的失败环节</h2><aside>每列独立计数。有效抬升要求双指接触且抬升超过 55 毫米至少 4 个控制点。放稳单独按终点判定。</aside>'
    h+=table(['模型','仅预测闭爪','实测 ≤45 mm','双指曾接触','有效抬升','放稳','安全拦截'],
             [[name]+[stats['fresh'][k][field] for field in ('forecast_only','closed45','both_steps','lifted','placed','blocked')]
              for name,k in zip(TITLES,KEYS)])
    h+='<aside>“仅预测闭爪”表示预测曾给出 ≤45 mm 的开度，但在全部选用的目标中均大于 45 mm。只统计实际运行时段内的预测。在回放中选择站立样本可查看每次预测及同一时刻最终选用的目标。</aside>'
    h+='<h2>站立抓取位置</h2><aside>实测夹爪开度首次降至 45 毫米时，按三版顺序给出相对头部中心的高度偏差，正数表示偏高。未达到该开度时没有高度读数。该阈值只用于诊断。</aside>'
    h+=table(['编号及分组']+TITLES+['高度偏差 mm'],[[f'<button data-case="{j}">{trials[j]["title"]}</button>']+[flag(r[k]) for k in KEYS]+[' / '.join(fmt(r[k]['diagnosis']['z_mm']) for k in KEYS)] for j,r in enumerate(rows) if r['kind']=='standing'])
    h+='<h2>躺姿回归测试</h2>'
    h+=table(['编号及分组']+TITLES,[[f'<button data-case="{j}">{trials[j]["title"]}</button>']+[flag(r[k]) for k in KEYS] for j,r in enumerate(rows) if r['kind']!='standing'])
    h+='<h2>判定口径</h2><p>放稳要求玩偶中心投影落在半径 50 毫米的贴纸内，接触桌面后稳定，最后半秒与夹爪分离，无安全违规。严格通过另要求双指接触且抬升超过 55 毫米至少 4 个控制点，末帧开度大于 140 毫米等。控制频率为 20 Hz，物理 240 Hz，渲染 60 Hz。每次预测 50 点，执行 10 点后重观测。</p>'
    h+='<p>新增测试沿用同一站立朝向。原留出组参与过此前选模。旧起点续训前的数据沿用上一轮记录。动作通过本地管道传给仿真脚本，由 PhysX 接收关节目标。未接入 ROS 2 或真机。</p><a href="comparison.json">逐条评分</a>　<a href="manifest.json">纠偏示范清单</a></main><script>'
    h+='const trials='+json.dumps(trials,ensure_ascii=False).replace('</','<\\/')+';'
    return h+"""const get=id=>document.getElementById(id);
function show(i,play){
 let a=trials[i],v=get('player');get('choose').value=i;get('details').innerHTML=a.details;get('direct').href=a.clip;
 if(play){v.pause();v.src=a.clip;v.load();v.play().catch(()=>{});}
}
get('choose').onchange=e=>show(+e.target.value,true);
for(const b of document.querySelectorAll('[data-case]'))b.onclick=()=>{show(+b.dataset.case,true);get('viewer').scrollIntoView()};
show(0,false);</script></html>"""

