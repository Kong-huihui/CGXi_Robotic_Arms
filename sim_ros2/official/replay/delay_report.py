"""Generate an offline interactive plot from delay.sh JSONL outputs."""
import json
from pathlib import Path
import sys
import numpy as np

folder=Path(sys.argv[1])
profiles=['base','gain','lift','lead','wrist','mix']
data={k:[json.loads(l) for l in (folder/(k+'.jsonl')).open()][1:] for k in profiles}
clips=[]
for i,z in enumerate(data['base']):
    if 'rows' not in z:
        continue
    item={'title':f"第 {z['session']} 轮 · 第 {z['start']} 帧起 · {z['frames']/20:.1f} 秒"}
    for k in profiles:
        sample=data[k][i]
        assert (sample['session'],sample['start'])==(z['session'],z['start'])
        if 'excluded' in sample:
            item[k]=sample['excluded']
            continue
        a=np.array(sample['rows'])
        item[k]=np.round(a[:,[7,6,1,2,4,11]],3).tolist()
    clips.append(item)
report="""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>C6 跟随回放</title><style>
body{max-width:1000px;margin:4vh auto;padding:0 3%;background:#f5f7f9;color:#14324a;font:16px/1.65 system-ui}
b{color:#087965}h1{font-size:28px;margin:.3em 0}p,small{color:#506678}select,button{font:inherit;padding:6px;background:white;border:1px solid #bbc8d0;border-radius:6px;margin:4px 8px 4px 0}section{background:white;padding:18px;margin:14px 0;border-radius:12px}canvas,input{width:100%}#stats{font-variant-numeric:tabular-nums}label{white-space:nowrap}#point{font:15px/2 monospace}
</style><b>CGXI　/　C6　·　2026-12-17</b><h1>手柄目标与指尖反馈</h1>
<p>右臂 RMPflow 离线仿真　·　平移及转腕 100%　·　20 Hz　·　不连接真机</p>
<label>片段 <select id="clip"></select></label><label>对照方案 <select id="profile"><option value="gain">位置增益 110</option><option value="lift">增益 110 ＋ 上抬补偿</option><option value="lead">20% 关节预测</option><option value="wrist">姿态权重减半</option><option value="mix">强补偿试验（部分片段未通过）</option></select></label>
<section id="stats"></section><section><select id="axis"><option value="1">相对高度（mm）</option><option value="2">三维位置误差（mm）</option><option value="3">朝向误差（°）</option></select>
<span style="color:#526879" id="legend">━ 手柄目标　</span><span style="color:#bf5925">━ 原参数　</span><b>━ 对照方案</b>
<canvas id="chart" width="1600" height="560"></canvas><input type="range" id="frame" min="0"><div id="point"></div></section>
<p>拖动滑块查看每一帧。高度以本次握住侧键时为零点。横轴为仿真秒数。无新输入时保持上次目标，这些帧不计入误差统计。下方曲线只比较当前片段，上方统计按可比帧加权。</p>
<small>以实际日志中的滤波后目标和开度为输入。前三轮拟合关节响应，第四轮核验。共 29 个接管片段，第三轮第 62 帧起的片段因原参数路径自碰净距 19.80 mm 未满足 20 mm 要求而剔除。使用标定模型检查关节插值路径和模拟反馈。未模拟毛绒接触，不能用于实机放行。</small>
<script>
const clips=DATASET, $=id=>document.getElementById(id), sel=$('clip'), sl=$('frame'), ctx=$('chart').getContext('2d');
clips.forEach((a,i)=>sel.add(new Option(a.title,i)));sel.selectedIndex=clips.length-1;
function reset(){sl.max=clips[sel.value].base.length-1; sl.value=sl.max; draw()}
function draw(){
const k=$('profile').value,a=clips[sel.value],j=+$('axis').value,idx=+sl.value;
const ok=clips.filter(c=>Array.isArray(c[k])),base=ok.flatMap(c=>c.base).filter(x=>x[5]),test=ok.flatMap(c=>c[k]).filter(x=>x[5]);
const sum=(xs,i)=>xs.reduce((v,x)=>v+x[i],0),avg=(xs,i)=>(sum(xs,i)/xs.length).toFixed(2);
$('stats').innerHTML='<b>共同通过 '+ok.length+' 段 · '+test.length+' 帧</b>　原参数 → 对照方案<br>平均位置误差 '+avg(base,2)+' → '+avg(test,2)+' mm　　平均朝向误差 '+avg(base,3)+' → '+avg(test,3)+'°　　六轴累计行程变化 '+((sum(test,4)/sum(base,4)-1)*100).toFixed(1)+'%';
ctx.clearRect(0,0,1600,560);ctx.font='24px sans-serif';$('legend').hidden=j!==1;
if(typeof a[k]==='string'){$('point').textContent='未通过仿真检查，已排除该片段。'+a[k];return}
let lines=[[a.base.map(r=>r[j]),'#bf5925','原参数'],[a[k].map(r=>r[j]),'#087965','对照方案']];
if(j===1)lines.unshift([a.base.map(r=>r[0]),'#526879','目标']);
let all=lines.flatMap(t=>t[0]),lo=Math.min(0,...all),hi=Math.max(1,...all),x=i=>105+1440*i/Math.max(1,a.base.length-1),y=v=>485-440*(v-lo)/(hi-lo);
ctx.fillStyle='#526879';for(let i=0;i<=5;i++){let h=485-i*88;ctx.fillText((lo+(hi-lo)*i/5).toFixed(1),4,h+7);ctx.fillRect(105,h,1440,1);ctx.fillText(((a.base.length-1)*i/100).toFixed(1)+'s',85+i*288,534)}
for(const [vals,c] of lines){ctx.strokeStyle=c;ctx.lineWidth=4;ctx.beginPath();vals.forEach((v,i)=>ctx.lineTo(x(i),y(v)));ctx.stroke()}
ctx.fillRect(x(idx),35,2,455);$('point').textContent=(idx*.05).toFixed(2)+' s　'+lines.map(([v,c,n])=>n+' '+v[idx].toFixed(1)+(j===3?'°':' mm')).join('　')
}
sel.onchange=reset;sl.oninput=$('profile').onchange=$('axis').onchange=draw;reset()
</script></html>"""
Path(sys.argv[2]).write_text(report.replace('DATASET',json.dumps(clips,ensure_ascii=False)))
