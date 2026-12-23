"""Paired evaluation with unmodified reference scoring and paired camera replay."""
import json,statistics,subprocess,sys,html
from pathlib import Path
from unittest.mock import patch
import numpy as np
import sim_results as audit
from training_cases import selection,ROOT,read

OUT=ROOT/'run/no_gap'
BASE={'train':ROOT/'run/train_closed_loop','validation':ROOT/'run/closed_loop'}
LABEL={'train':'训练抽样','validation':'留出验证'}
def write(file,content):
    tmp=file.with_suffix('.part')
    tmp.write_text(content)
    tmp.replace(file)

def render_pair(old,new):
    target=new/'paired.mp4'
    if target.exists() and (new/'still.png').exists():return
    audit.video(new)
    temp=target.with_suffix('.tmp.mp4')
    subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-y','-threads','2','-i',str(old/'views.mp4'),
        '-threads','2','-i',str(new/'views.mp4'),'-filter_complex','[0:v][1:v]vstack=inputs=2[v]','-map','[v]',
        '-threads','2','-c:v','libx264','-preset','veryfast','-crf','17','-pix_fmt','yuv420p','-movflags','+faststart',str(temp)],check=True)
    temp.replace(target)
    subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-y','-threads','2','-i',str(target),'-frames:v','1','-threads','1',str(new/'still.png')],check=True)

def crossing(commands):
    k=np.flatnonzero(commands[:,6]<95.)
    return int(k[0]) if len(k) else None

def gap_series(command,state,contact):
    # Signals are recorded just before issuing each successive 20 Hz command.
    assert len(command)==len(state)==len(contact)
    assert np.isfinite(command).all() and np.isfinite(state).all()
    return {'command':np.round(command.astype(float),2).tolist(),
            'measured':np.round(state.astype(float),2).tolist(),
            'contact':np.sum(contact,axis=1,dtype=int).tolist()}

def trace(folder,cfg,group,ids):
    with patch.multiple(audit,CFG=cfg,SPLIT=group,IDS=ids):
        m=audit.audit(folder)
    with np.load(folder/'rollout.npz') as d:
        m['close']=crossing(d['target'])
        m['series']=gap_series(d['target'][:,6],d['state'][:,13],d['touch'][:,1,:])
        m['gap_at_3_5s_mm']=round(float(d['state'][70,13]),2) if len(d['state'])>70 else None
        m['closest_tip_xy_mm']=round(float(np.linalg.norm(d['tips'][130:,:2]*1000-[205,-272],axis=1).min()),2) if len(d['tips'])>130 else None
    return m

def summarize(rows,condition):
    part=[a[condition] for a in rows]
    count=lambda k:sum(bool(r[k]) for r in part)
    early=[(a['demo_close']-a[condition]['close'])/20 for a in rows if a[condition]['close'] is not None]
    return dict(n=len(part),placed=count('placed'),strict=count('success'),lifted=count('lifted'),
                touched=count('one_or_more_steps'),both=count('both_steps'),transported=count('transported'),
                blocked=count('blocked'),hits=count('contact_table'),no_close=len(part)-len(early),
                early=sum(x>0 for x in early),median_early_s=round(statistics.median(early),3) if early else None,
                mean_gap_3_5_mm=round(statistics.mean(r['gap_at_3_5s_mm'] for r in part if r['gap_at_3_5s_mm'] is not None),2) if any(r['gap_at_3_5s_mm'] is not None for r in part) else None)

def collect(cfg):
    old=read(ROOT/'run/extension/summary.json')
    assert old['best_sha256']==cfg['baseline_sha256']
    selected=dict(cfg,best_sha256=cfg['selected_sha256'])
    rows=[]
    for group,folder in BASE.items():
        ids=selection(group)
        old_rows={r['id']:r for r in read(folder/'summary.json')['rows']}
        for i in ids:
            path=f'episode_{i:03}'
            src=folder/path
            dst=OUT/group/path
            if not (dst/'score.json').exists():continue
            a=trace(src,old,group,ids)
            b=trace(dst,selected,group,ids)
            assert a['session']!=b['session'] and a['placed']==old_rows[i]['placed'] and a['success']==old_rows[i]['success']
            for k in ['id','task','kind','epoch','period','horizon','control_hz','physics_hz','render_hz','grip_percent','noise','timeout']:
                assert a[k]==b[k]
            assert np.linalg.norm(np.array(a['start_center'])-b['start_center'])<.001
            with np.load(ROOT/'data'/path/'signals.npz') as sig:
                demo=crossing(sig['action'])
                series=gap_series(sig['action'][:,6],sig['state'][:,6],sig['touch'])
            assert demo is not None
            row=dict(id=i,group=group,pose=audit.ZH[b['kind']],demo_close=demo,demo=series,before=a,after=b,
                     folder=group+'/'+path)
            rows.append(row)
            print('PAIR',i,'placed',a['placed'],b['placed'],'strict',a['success'],b['success'],'close',demo,a['close'],b['close'],flush=True)
            render_pair(src,dst)
    return rows

def table(headers,rows):
    return '<div class="sheet"><table><thead><tr>'+''.join(f'<th>{c}</th>' for c in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{c}</td>' for c in row)+'</tr>' for row in rows)+'</tbody></table></div>'

def vs(a,b,fmt):
    return ' → '.join(format(x,fmt) if x is not None else '—' for x in (a,b))

def timing(a):
    t=[(a['demo_close']-a[k]['close'])/20 if a[k]['close'] is not None else None for k in ('before','after')]
    return vs(*t,'+.2f')

def page(data):
    s=data['summary']
    rows=data['rows']
    first=next((x for x in rows if not x['before']['placed'] and x['after']['placed']),rows[0])
    h='''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>SmolVLA 夹爪反馈对照</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f5f8;color:#172f46;font:15px/1.6 system-ui,"Noto Sans CJK SC",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1080px;margin:25px auto;padding:0 22px 25px}header{border-bottom:2px solid #194873;padding-bottom:12px}
h1{font-size:28px;margin:4px 0}h2{font-size:19px;margin:20px 0 9px}p{margin:6px 0;color:#465c72}b{color:#086955}a,button{color:#185c98}
.sheet{overflow:auto;border:1px solid #d9e2ed;border-radius:10px;background:white}table{border-collapse:collapse;width:100%;white-space:nowrap}
td,th{padding:7px 14px;text-align:right}td:first-child,th:first-child{text-align:left}th{background:#e6eef7;color:#345672;font-size:13px}
tr+tr td{border-top:1px solid #e3e9f0}button{background:transparent;border:0;padding:0;font:inherit;font-weight:600;cursor:pointer}
button:hover{text-decoration:underline}tr.on{background:#e4f1fc;box-shadow:inset 4px 0 #1864a3}aside,small,footer{font-size:13px;color:#465e76}
aside,footer{margin:9px 0}video{width:100%;max-width:830px;display:block;border-radius:8px;background:#172f46;aspect-ratio:1.6}
#duo{display:grid;grid-template-columns:3.5fr 2fr;gap:15px;align-items:start}#examples{max-height:397px;overflow:auto}
#examples th{position:sticky;top:0}#examples tr{cursor:pointer}#examples td,#examples th{padding:6px 10px}
#examples td:not(:first-child){text-align:center}#examples tr:hover{background:#ebf4fc}
#curve{margin-top:10px;border:1px solid #d9e2ed;border-radius:10px;padding:10px 14px;background:#fff}
#curve select{font:inherit;color:#183f66;border:1px solid #a3b7cb;border-radius:5px;padding:1px 4px}
#plot{display:block;cursor:crosshair;width:100%;height:185px;touch-action:pan-y}
#key{display:flex;gap:6px 24px;flex-wrap:wrap;align-items:baseline;font-size:14px}#clock{margin-left:auto}
@media(max-width:760px){main{padding:0 12px}h1{font-size:22px}#duo{grid-template-columns:1fr}td,th{padding:6px 10px}#examples{max-height:244px}}
</style><main><header><b>CGXi　/　Isaac Sim　/　SmolVLA 第 12 轮</b>
<h1>去掉夹爪开度输入后，能放稳奶娃吗？</h1>
<p>原模型输入六关节角和实测开度。对照模型只输入六关节角。两者均读取顶部和右腕 RGB 及姿态指令，并输出六关节角和连续夹爪开度。</p></header>
<h2>同一起点的闭环结果</h2><aside>各列均为原模型 → 去掉开度输入。前五项为次数，最后一项为相对示范的提前秒数。</aside>'''
    summary=[]
    for group in ['train','validation','all']:
        a,b=s[group]['before'],s[group]['after']
        summary.append([LABEL.get(group,'合计')+f'（{a["n"]}）']+
            [vs(a[k],b[k],'d') for k in ['placed','strict','touched','lifted','blocked']]+[vs(a['median_early_s'],b['median_early_s'],'+.3f')])
    h+=table(['样本数','实际放稳','严格通过','曾接触','抬升达标','拦截','闭爪提前中位数 (s)'],summary)
    a,b=s['all']['before'],s['all']['after']
    h+=f'''<p>原先失败、这次放稳 {s["gains"]} 条，原先放稳、这次失败 {s["losses"]} 条。两次都放稳 {s["both"]} 条。</p>
<p>目标开度比示范更早降至 95 毫米以下的次数为 {a["early"]} → {b["early"]}，未降至该阈值的次数为 {a["no_close"]} → {b["no_close"]}。第 3.5 秒的平均实测开度为 {vs(a["mean_gap_3_5_mm"],b["mean_gap_3_5_mm"],".1f")} 毫米。</p>
<h2>同一时钟下的双视角回放</h2><aside>上排为原模型，下排为去掉开度输入的模型。每排左侧为固定顶视，右侧为腕视。选择表格行可切换视频。</aside>
<div id="duo"><div><video controls playsinline preload="metadata" id="movie" poster="{first["folder"]}/still.png" src="{first["folder"]}/paired.mp4"></video><p id="title"></p><small id="detail"></small>　<button id="jump">跳至示范闭爪时刻</button>　<a id="direct" href="{first["folder"]}/paired.mp4">打开视频</a></div><div id="examples">'''
    def flag(r):return '<b>放稳</b>' if r['placed'] else '拦截' if r['blocked'] else '未放稳'
    h+=table(['场景','原模型','无开度'],[[f'<button data-id="{r["id"]}">▶ {r["id"]:03} {r["pose"]} · {LABEL[r["group"]][:2]}</button>',flag(r['before']),flag(r['after'])] for r in rows])
    h+='''</div></div><div id="curve"><div id="key">
<select id="metric" aria-label="开度曲线类型"><option value="command">目标开度 (mm)</option><option value="measured">实测开度 (mm)</option></select>
<span id="demo"></span><span id="before"></span><span id="after"></span><strong id="clock"></strong></div>
<canvas id="plot" role="img" aria-label="示范、原模型和去掉开度输入后的夹爪开度随时间变化"></canvas>
<small>点击曲线可定位到回放中的对应时刻。每 50 毫秒采样一次，实测开度取下发指令前的反馈。接触指示来自仿真的指垫接触记录。示范在 15 秒结束，模型继续执行至 18 秒。</small></div>
<h2>离线预测误差</h2><p>每次给模型原示范中的相机画面和状态，比较未来前 10 个动作。每组 3,010 个动作。</p>'''
    items=[]
    for group,label in LABEL.items():
        a,b=[data['offline'][k][group] for k in ['before','after']]
        items.append([label,vs(a['joint_deg'],b['joint_deg'],'.3f'),vs(a['gap_mm'],b['gap_mm'],'.2f')])
    h+=table(['相同的 10 条轨迹','关节角误差 (°)','开度误差 (mm)'],items)
    a,b=[data['dense'][k] for k in ['before','after']]
    h+=f'''<p>另用完整的 50 点预测窗口复核留出集。每一帧都重新预测，排除末尾填充，累计 {a["valid_predictions"]:,} 个有效预测。关节角误差为 {vs(a["joint_deg"],b["joint_deg"],".3f")}°，开度误差为 {vs(a["gap_mm"],b["gap_mm"],".2f")} 毫米。</p>
<h2>逐条核对</h2><aside>闭爪时刻按目标开度首次小于 95 毫米计算，正数为比示范早，负数为晚。未达到该开度的条目以横线显示，不进入时差中位数。该阈值不参与放稳判定。</aside>'''
    h+=table(['编号与姿态','闭爪提前 (s)','最大抬升 (mm)','终点偏差 (mm)','末帧开度 (mm)'],
             [[f'{r["id"]:03}　{r["pose"]}',timing(r)]+[vs(r['before'][k],r['after'][k],'.1f') for k in ['lift_mm','center_error_mm','last_gap_mm']] for r in rows])
    h+='<h2>按初始姿态看放稳次数</h2><aside>每种姿态只有 2 个训练起点和 2 个留出起点。</aside>'
    h+=table(['初始姿态','训练抽样（2）','留出验证（2）','合计（4）'],
             [[name]+[vs(*s['by_pose'][name][g],'d') for g in ['train','validation','all']] for name in audit.ZH.values()])
    h+='''<h2>判定口径</h2><p>实际放稳要求身体中心投影进入半径 50 毫米的贴纸，抬升峰值后接触桌面，底部离桌面小于 4 毫米，最后半秒稳定、无指垫接触，无安全违规。严格通过沿用采集脚本，还检查双指接触时抬升超过 55 毫米至少 4 个控制点、末帧开度超过 140 毫米等条件。</p>
<p>两组均沿用相同 20 个起点和噪声，每个起点每模型运行一次。控制 20 Hz，物理 240 Hz，渲染 60 Hz。每次预检 50 点，执行 10 点后重观测。夹持力度 20%。两组均使用第 12 轮权重，10,164 次更新。结果仅反映这次仿真，留出样本曾用于选模。</p>
<footer><a href="comparison.json">逐条数据</a> · <a href="history.json">训练记录</a> · <a href="reloaded.json">权重复核</a></footer></main><script>
const data='''+json.dumps(rows,ensure_ascii=False).replace('</','<\\/')+''';
const get=id=>document.getElementById(id);
const movie=get('movie'), plot=get('plot'), left=38, right=18;
const lines=[['demo','示范','#536579'],['before','原模型','#b4520d'],['after','无开度输入','#007770']];
let active;
function draw(){
 if(!active)return;
 const w=plot.clientWidth,h=plot.clientHeight,d=window.devicePixelRatio||1;
 const c=plot.getContext('2d'), metric=get('metric').value;
 if(plot.width!==Math.round(w*d)||plot.height!==Math.round(h*d)){
   plot.width=Math.round(w*d);plot.height=Math.round(h*d);
 }
 c.setTransform(d,0,0,d,0,0);c.clearRect(0,0,w,h);
 const t=Math.min(18,movie.currentTime),i=Math.min(359,Math.floor(t*20+0.00001));
 const groups=[active.demo,active.before.series,active.after.series];
 const max=Math.max(160,Math.ceil(Math.max(...groups.flatMap(s=>s[metric]))/20)*20);
 const x=s=>left+(w-left-right)*s/18,y=g=>h-24-(h-38)*g/max;
 const stroke=(a,b,e,f,color,width)=>{
   c.beginPath();c.moveTo(a,b);c.lineTo(e,f);c.strokeStyle=color;c.lineWidth=width;c.stroke();
 };
 c.font='12px system-ui';c.fillStyle='#536579';c.textAlign='right';
 for(const g of [0,50,95,150]){
   stroke(left,y(g),x(18),y(g),g===95?'#acc0d2':'#e0e7ee',1);
   c.fillText(g,left-7,y(g)+4);
 }
 c.textAlign='center';
 for(let s=0;s<=18;s+=w<500?3:2){
   c.fillText(s+'s',x(s),h-5);stroke(x(s),y(0),x(s),y(max),'#edf1f5',1);
 }
 stroke(x(t),y(0),x(t),y(max),'#3c536d',1.2);
 get('clock').textContent=t.toFixed(2)+' s';
 lines.forEach(([k,name,color],j)=>{
   const a=groups[j], v=a[metric][i], label=get(k);
   label.style.color=color;
   label.textContent=name+'　'+(v===undefined?'—':v.toFixed(1)+' · '+['无接触','单指','双指'][a.contact[i]]);
   c.beginPath();c.strokeStyle=color;c.lineWidth=2.2;c.setLineDash(j===0?[6,4]:[]);
   a[metric].forEach((n,z)=>c.lineTo(x(z/20),y(n)));c.stroke();c.setLineDash([]);
   if(v!==undefined){c.beginPath();c.arc(x(t),y(v),4,0,Math.PI*2);c.fillStyle=color;c.fill();}
 });
}
plot.onclick=e=>{
 const s=18*(e.clientX-plot.getBoundingClientRect().left-left)/(plot.clientWidth-left-right);
 movie.pause();movie.currentTime=Math.max(0,Math.min(18,s));draw();
};
get('metric').onchange=draw;
get('jump').onclick=()=>{movie.pause();movie.currentTime=active.demo_close/20;draw();};
for(const event of ['timeupdate','seeked','loadedmetadata','pause'])movie.addEventListener(event,draw);
window.addEventListener('resize',draw);
function loadTrial(id,play){
 const r=data.find(x=>x.id===id), v=get('movie'), url=r.folder+'/paired.mp4';
 active=r;
 get('direct').href=url;
 get('title').textContent=String(id).padStart(3,'0')+'　'+r.pose+'　·　'+r.before.label+' → '+r.after.label;
 get('detail').textContent='终点偏差 '+r.before.center_error_mm.toFixed(1)+' → '+r.after.center_error_mm.toFixed(1)+' 毫米';
 if(play){v.pause();v.poster=r.folder+'/still.png';v.src=url;v.load();v.play().catch(()=>{});}
 for(const b of document.querySelectorAll('button[data-id]'))b.closest('tr').classList.toggle('on',+b.dataset.id===id);
 draw();
}
for(const b of document.querySelectorAll('button[data-id]'))b.closest('tr').onclick=()=>loadTrial(+b.dataset.id,true);
loadTrial('''+str(first['id'])+''',false);</script></html>'''
    return h

def main():
    cfg=read(OUT/'summary.json')
    assert read(OUT/'reloaded.json')['selected_sha256']==cfg['selected_sha256']
    rows=collect(cfg)
    if '--partial' in sys.argv:return
    assert len(rows)==len(set(r['id'] for r in rows))==20
    assert len(set(r['after']['session'] for r in rows))==20
    data={'rows':rows,'summary':{},'offline':{'before':read(BASE['train']/'matched_offline.json'),'after':read(OUT/'matched_offline.json')}}
    assert data['offline']['before']['weights']==cfg['baseline_sha256'] and data['offline']['after']['weights']==cfg['selected_sha256']
    data['dense']={k:read(folder/'reloaded.json')['dense']['all'] for k,folder in [('before',ROOT/'run/extension'),('after',OUT)]}
    assert data['dense']['before']['valid_predictions']==data['dense']['after']['valid_predictions']==138250
    stats=data['summary']
    stats['by_pose']={name:{} for name in audit.ZH.values()}
    for group in ['train','validation','all']:
        subset=[r for r in rows if group=='all' or r['group']==group]
        if group!='all':
            for k in ['before','after']:
                assert [x['id'] for x in data['offline'][k][group]['per_episode']]==[r['id'] for r in subset]
        stats[group]={condition:summarize(subset,condition) for condition in ['before','after']}
        for name,counts in stats['by_pose'].items():
            trials=[r for r in subset if r['pose']==name]
            assert len(trials)==(4 if group=='all' else 2)
            counts[group]=[sum(r[k]['placed'] for r in trials) for k in ['before','after']]
    for key,pattern in [('gains',(False,True)),('losses',(True,False)),('both',(True,True))]:
        stats[key]=sum((r['before']['placed'],r['after']['placed'])==pattern for r in rows)
    print('SUMMARY',stats)
    write(OUT/'comparison.json',json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
    write(OUT/'report.html',page(data))

if __name__=='__main__':main()
