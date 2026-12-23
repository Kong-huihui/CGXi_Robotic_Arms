"""Self-contained local viewer. Clips contain only actual simulator frames."""
import json,html
from sim_results import ZH

def build(data,dataset):
    models=['parent','control','mixed']
    names=['续训前','仅原示范','加入纠偏']
    rows=data['rows']
    val=data['summary']['validation']
    h="""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SmolVLA 纠偏实验</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f5f8;color:#183752;font:15px/1.65 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1100px;margin:auto;padding:26px 20px}h1{font-size:28px;margin:3px 0}h2{font-size:19px;margin:19px 0 6px}small,p,aside{color:#435f75;margin:5px 0}
aside{font-size:14px}b{color:#006853}table{border-collapse:collapse;text-align:right;width:100%;white-space:nowrap;background:white}
th,td{padding:7px 13px;border-bottom:1px solid #dbe5ee}th{background:#e2eaf3;color:#385270;font-size:13px}
th:first-child,td:first-child{text-align:left}section{overflow:auto;border-radius:8px;border:1px solid #d6e1ec}
#replay{display:grid;grid-template-columns:1.13fr 1fr;gap:18px;align-items:start}video{display:block;width:100%;background:#0a1524;border-radius:8px}
select{max-width:100%;font:inherit;border:1px solid #a6bbcd;padding:6px;border-radius:5px;color:#1a477a;background:white;margin-bottom:8px}
button{font:inherit;border:none;color:#12568e;cursor:pointer;background:transparent}button:hover{text-decoration:underline}
a{color:#105993}#detail td{font-size:13px;white-space:normal}#detail td,#detail th{padding:6px}
@media(max-width:850px){#replay{grid-template-columns:1fr}main{padding:16px 10px}}
</style><main><b>CGXi　/　Isaac Sim　/　单右臂 SmolVLA</b><h1>专家在接触前纠偏，模型能学会吗？</h1>"""
    def table(head,body):
        return '<section><table><thead><tr>'+''.join(f'<th>{x}</th>' for x in head)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{x}</td>' for x in r)+'</tr>' for r in body)+'</tbody></table></section>'
    def placed(k):return str(val[k]['placed'])+'/10'
    h+=f'<p>在 10 个留出起点上，自主放稳次数为续训前 <b>{placed("parent")}</b>，只用原示范 <b>{placed("control")}</b>，加入纠偏 <b>{placed("mixed")}</b>。每个起点每版只跑一次，留出集参与过以往选模。</p>'
    h+='<h2>自主执行结果</h2><aside>各版均无专家接管。偏差为第 3 秒相对同起点示范的六轴平均绝对角度误差，在组内取中位数。</aside>'
    lines=[]
    for g,label in [('validation','留出验证'),('train','训练抽样')]:
        for k,n in zip(models,names):
            m=data['summary'][g][k]
            lines.append([label+' · '+n,f"{m['placed']}/10",m['success'],m['lifted'],m['blocked'],f"{m['drift3']:.2f}°",f"{m['early']:+.3f} s"])
    h+=table(['每组 10 条','放稳','严格通过','抬升达标','拦截','第 3 秒偏差','闭爪提前中位数'],lines)
    h+='<h2>留出组接近时的关节偏差</h2><aside>单位为度。这里按相同时刻比较，动作快慢也会影响偏差。单凭该指标不能判断模型是否进入陌生状态。</aside>'
    h+=table(['相对示范','1 秒','2 秒','2.5 秒','3 秒','3.5 秒','4 秒'],
             [[n]+['—' if x is None else f'{x:.2f}' for x in val[k]['approach_deg']] for k,n in zip(models,names)])
    h+='<h2>按初始姿态看放稳次数</h2><aside>每个姿态有 2 个训练起点和 2 个留出起点。每格依次为续训前、仅原示范续训、加入纠偏。</aside>'
    def by_pose(pose,group):
        trials=[r for r in rows if r['pose']==pose and (group=='all' or r['group']==group)]
        return ' → '.join(str(sum(r[k]['placed'] for r in trials)) for k in models)
    h+=table(['初始姿态','留出验证（2）','训练抽样（2）','合计（4）'],
        [[pose]+[by_pose(pose,g) for g in ('validation','train','all')] for pose in ZH.values()])
    h+='<h2>同一起点对照</h2><p>三排依次为续训前、仅原示范、加入纠偏。每排左侧为顶部相机，右侧为腕部相机。被拦截后如无后续画面则显示黑色。</p>'
    cases=[dict(id=r['id'],title=f"{r['id']:03} {r['pose']} · "+('留出验证' if r['group']=='validation' else '训练抽样'),
        src=r['file'],details=[[n,r[k]['label'],r[k]['center_error_mm'],r[k]['lift_mm']] for k,n in zip(models,names)]) for r in rows]
    for v,r in zip(cases,rows):
        times=[r[k]['policy_close_s'] for k in models]
        stamp=lambda x:'未达到' if x is None else f'{x:.2f}'
        v['text']='目标开度首次小于 95 毫米的时间（秒）。示范为 '+stamp(r['parent']['demo_close_s'])+'，三排模型依次为 '+'、'.join(map(stamp,times))+'。'
    for m in dataset['rows']:
        cases.append(dict(title=f"{m['id']:03} {ZH[m['kind']]} · 专家接管",src=f"clips/expert_{m['id']:03}.mp4",
            text=f"专家在 {m['takeover']/20:.1f} 秒接管。人工额外偏移 {m['perturb_deg']:+.1f}°。接管前的数据全部排除在监督目标之外。",
            details=[['专家段','通过' if m['success'] else '失败',m['center_error_mm'],m['lift_mm']]]))
    h+='<div id="replay"><div><video id="v" playsinline controls preload="metadata" src="'+cases[0]['src']+'"></video></div><div><select id="choice" aria-label="选择回放">'+''.join(f'<option value="{j}">{r["title"]}</option>' for j,r in enumerate(cases))+'</select><div id="detail"></div><p id="note"></p><a id="link">打开视频</a>'
    h+=f"""<h2>训练设置</h2><p>共 {len(dataset['train'])} 条合格纠偏，{dataset['supervised']:,} 个专家动作。只用训练集起点，模型先根据实时图像接近玩偶，部分试验额外加入底座偏移。专家依据当前状态接管。</p>
<p>两版从第 12 轮同一权重各更新 500 步，每批 16 帧。纠偏版将其中 4 帧换成接管后的观测与专家动作。保留 20 Hz 控制、240 Hz 物理步进和 60 Hz 渲染，预测 50 点、每次执行 10 点。</p></div></div>"""
    h+='<h2>逐条放稳结果</h2><aside>点击左侧编号切换回放。下面的 20 条均为自主执行。</aside>'
    def flag(m):return '<b>放稳</b>' if m['placed'] else m['label']
    h+=table(['起点']+names,[[f'<button data-idx="{j}">▶ {cases[j]["title"]}</button>']+[flag(r[k]) for k in models] for j,r in enumerate(rows)])
    h+='<h2>验收与限制</h2><p>实际放稳要求玩偶中心投影位于半径 50 毫米的贴纸内，落桌稳定、最后半秒无夹爪接触且无安全违规。严格通过另要求双指接触且抬升超过 55 毫米至少 4 个控制点、末帧夹爪开度超过 140 毫米等。闭爪时间按目标开度首次低于 95 毫米计算，未达到的不参与中位数。</p>'
    h+='<p>纠偏采集共尝试 24 次，3 次因指垫离桌面不足 10 毫米被预检拦截，1 次因接管前已经接触玩偶而排除。另选训练起点补足 20 条。仅检查抓取前的纠偏，未训练抓空重试。原模型数据沿用之前的仿真记录。仅限仿真。</p><a href="comparison.json">试验数据</a>　<a href="manifest.json">纠偏清单</a></main><script>'
    h+='const cases='+json.dumps(cases,ensure_ascii=False).replace('</','<\\/')+';'
    h+="""const $=id=>document.getElementById(id);
function show(i,play){
 const x=cases[i],v=$('v');$('choice').value=i;$('link').href=x.src;
 $('detail').innerHTML='<section><table><tr><th>模型</th><th>状态</th><th>终点偏差 mm</th><th>抬升 mm</th></tr>'+x.details.map(z=>'<tr><td>'+z[0]+'</td><td>'+z[1]+'</td><td>'+z[2].toFixed(1)+'</td><td>'+z[3].toFixed(1)+'</td></tr>').join('')+'</table></section>';
 $('note').textContent=x.text||'';
 if(play){v.pause();v.src=x.src;v.load();v.play().catch(()=>{});}
}
$('choice').onchange=()=>show(+$('choice').value,true);
for(const b of document.querySelectorAll('button[data-idx]'))b.onclick=()=>{show(+b.dataset.idx,true);$('replay').scrollIntoView()};
show(0,false);</script></html>"""
    return h
