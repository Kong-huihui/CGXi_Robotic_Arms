"""Single-file preview built solely from recorded RGB frames and accepted episodes."""
from pathlib import Path
import numpy as np
import cv2,base64,json
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'run'
def picture(x):
    ok,bytes_=cv2.imencode('.jpg',cv2.cvtColor(x,cv2.COLOR_RGB2BGR),[cv2.IMWRITE_JPEG_QUALITY,88])
    assert ok
    return 'data:image/jpeg;base64,'+base64.b64encode(bytes_).decode()
entries=[]
for i in range(100):
    src=ROOT/f'data/episode_{i:03}'
    info=json.loads((src/'episode.json').read_text())
    a=np.load(src/'rgb.npy',mmap_mode='r')
    n=info['steps']
    times=[0,round(.30*n),round(.50*n),round(.73*n),n-1]
    entries.append(dict(id=i,k=info['kind'],split=info['split'],zh=info['task_zh'],en=info['task'],
              lift=info['lift_mm'],err=info['center_error_mm'],secs=[round(t/20,2) for t in times],
              frames=[[picture(a[t,j]) for t in times] for j in (0,1)]))
summary=json.loads((OUT/'verified.json').read_text())
page='''<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CGXi · 右臂单臂抓取示范</title>
<style>
*{box-sizing:border-box}body{background:#eef3f7;color:#132e41;margin:0;font:15px/1.55 system-ui,"Noto Sans CJK SC",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1240px;margin:0 auto;padding:30px 28px}header,.line,nav{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header,.line{justify-content:space-between}h1{font-size:29px;margin:2px 0}h2{font-size:18px;margin:0}
small,p,footer{color:#49657a;margin:4px 0 0}.tag{color:#1163c1;letter-spacing:.11em;font-weight:700}
section{border:1px solid #d4e0ea;border-radius:14px;padding:21px;background:white;margin:16px 0}
button,select{border:1px solid #c5d3df;padding:7px 13px;border-radius:8px;background:white;cursor:pointer;color:#254258;font:inherit}
button:hover,button.chosen{color:white;background:#0c548f;border-color:#0c548f}
nav button{flex:1;white-space:nowrap}nav{margin-top:18px}#prompts{border-left:4px solid #3e84dc;padding:4px 15px;background:#f0f6fc;margin:18px 0}
#frames{display:grid;grid-template-columns:repeat(5,1fr);gap:7px;text-align:center;min-width:720px}
img{width:100%;display:block;border-radius:7px}#frames label{text-align:left;grid-column:1/-1;font-weight:600;font-size:14px}
em{font-style:normal;color:#047862;font-weight:600}.scroll{overflow:auto}.note{color:#52687a;font-size:13px}
.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:18px;background:#123959;color:white}
.metrics strong{display:block;font-size:25px}.metrics span{color:#bcd6eb}
#numbers{display:grid;grid-template-columns:repeat(10,1fr);gap:6px;margin-top:10px}
#numbers button{padding:5px;font-size:14px}
@media(max-width:750px){main{padding:12px}section{padding:13px}.metrics{grid-template-columns:1fr 1fr}#numbers{grid-template-columns:repeat(5,1fr)}}
</style>
<main>
<header><div><small class="tag">CGXi　 /　 ISAAC SIM　 /　 SMOLVLA</small><h1>右臂将奶娃放到蓝色贴纸上</h1><p>仿真示范集 · 100 个不同起点 · 5 种初始姿态 · 松爪后姿态不限</p></div>
<div>训练 90 条　／　验证 10 条</div></header>
<section class="metrics" id="metrics"></section>
<nav id="poses"></nav>
<section>
<div class="line"><h2 id="case"></h2><div id="outcome"></div></div>
<div id="prompts"></div>
<div class="scroll"><div id="frames"></div></div>
<p class="note">画面来自实际录制的两路 RGB。时间按仿真时钟计算，控制点与图像同步采样。</p>
</section>
<section>
<div class="line"><h2>切换同姿态示范</h2><small>标有「验」的编号留作验证</small></div><div id="numbers"></div>
</section>
<footer>模型可见两路图像、右臂六轴角度、夹爪开度及英文提示。提示只描述姿态与目标。中心误差由玩偶身体中心投影与贴纸圆心计算，贴纸半径为 50 mm。此处展示的是规划器生成并通过物理仿真验收的示范，不能用来推断模型成功率或实机表现。</footer>
</main>
<script>
const data=__ROWS__,summary=__SUMMARY__,get=x=>document.getElementById(x);
const names=['站立','左侧躺','右侧躺','仰卧','俯卧'];
const button=(text,id,on)=>'<button class="'+(on?'chosen':'')+'" onclick="show('+id+')">'+text+'</button>';
get('metrics').innerHTML=[['同步采样',summary.steps.toLocaleString()+' 帧'],['双相机画面',summary.images.toLocaleString()+' 张'],['控制频率','20 Hz'],['最大中心误差',summary.max_center_error_mm.toFixed(2)+' mm']].map(([s,k])=>'<div><span>'+s+'</span><strong>'+k+'</strong></div>').join('');
function show(id){
 const r=data[id],k=id%5;
 get('poses').innerHTML=names.map((label,i)=>button(label+'　20',i,k===i)).join('');
 get('numbers').innerHTML=data.filter(x=>x.k===r.k).map(x=>button('#'+x.id+(x.split==='validation'?' 验':''),x.id,x.id===id)).join('');
 get('case').textContent='#'+id+'　'+names[k]+'　·　'+(r.split==='validation'?'验证集':'训练集');
 get('outcome').innerHTML='抬升 '+r.lift.toFixed(1)+' mm　　中心误差 '+r.err.toFixed(2)+' mm　　<em>已松爪并停稳</em>';
 get('prompts').innerHTML='<b>'+r.zh+'</b><p>'+r.en+'</p>';
 get('frames').innerHTML=r.secs.map(t=>'<small>'+t+' s</small>').join('')+r.frames.map((pics,j)=>'<label>'+['顶部相机','右腕相机'][j]+'</label>'+pics.map((src,l)=>'<img alt="第 '+r.secs[l]+' 秒" src="'+src+'">').join('')).join('');
}show(1);
</script></html>'''
(OUT/'gallery.html').write_text(page.replace('__ROWS__',json.dumps(entries,ensure_ascii=False)).replace('__SUMMARY__',json.dumps(summary)))
