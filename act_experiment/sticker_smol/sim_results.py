"""Audit Isaac Sim physics traces and encode the two simulated camera streams."""
import html,json,subprocess,sys
from pathlib import Path
import numpy as np
from training_cases import selection, DEST

ROOT=Path(__file__).resolve().parent
SPLIT='train' if '--matched-train' in sys.argv else 'validation'
OUT=DEST if SPLIT=='train' else ROOT/'run/closed_loop'
IDS=selection(SPLIT)
def read(p):return json.loads(p.read_text())
CFG=read(ROOT/'run/extension/summary.json')
ZH={'standing':'站立','left_side':'左侧躺','right_side':'右侧躺','face_up':'仰卧','face_down':'俯卧'}
def audit(folder):
    m=read(folder/'score.json')
    assert m['weights']==CFG['best_sha256'] and m['epoch']==12
    assert m['id'] in IDS and m['id'] in CFG[SPLIT+'_ids'] and m.get('split','validation')==SPLIT
    assert m['steps']*12==m['physics_steps'] or m['blocked']
    d=np.load(folder/'rollout.npz')
    n=len(d['state'])
    if not m['blocked']:
        assert n==m['steps']==360 and d['raw'].shape==(36,50,7)
        assert np.array_equal(d['target'],d['raw'][:,:10,:].reshape(-1,7))
        assert np.max(np.abs(d['state'][:,:6]))<.25 and np.isfinite(d['raw']).all()
    xyz=d['centres']*1000
    xy_error=np.linalg.norm(xyz[:,:2]-[205,-272],axis=1)
    lift=xyz[:-1,2]-xyz[0,2]
    right=d['touch'][:,1]
    first=np.flatnonzero(right.any(1))
    both=right.all(1)
    raised=both & (lift>55)
    assert int(raised.sum())==m['held_lift_steps']
    assert abs(float(xy_error[-1])-m['center_error_mm'])<.001
    assert np.max(np.abs(xyz[0]-1000*np.array(m['start_center'])))<.01
    assert m['release']==bool(d['gap_m'][1]>.14 and not d['touch'][-6:].any())
    last=int(first[-1]) if len(first) else None
    clean=not m['blocked'] and not m['contact_table'] and not m['left_contact'] and m['start_shift_mm']<5 and np.linalg.norm(xyz[0,:2]-[-45,-272])<=100
    if not m['blocked']:
        assert m['min_clearance_mm'][0]>10 and m['min_clearance_mm'][1]>20 and clean
    lifted=bool(raised.sum()>=4)
    inside=bool(xy_error[-1]<=50)
    detached=bool(not d['touch'][-10:].any())
    # Independent endpoint audit. Keep the collector's strict criteria untouched.
    peak=int(np.argmax(lift))
    returned=bool(d['table'][peak:].any() and abs(m['bottom_mm'])<4)
    landed=bool(clean and inside and detached and m['stable'] and returned)
    clear=both & ~d['table'] & (lift>4)
    transported=bool(clear.sum()>=4 and (xy_error[:-1][clear].min()<xy_error[0]-50))
    strict=bool(clean and lifted and inside and m['release'] and m['stable'] and m['support'])
    assert strict==m['success']
    if m['blocked']:label='净距拦截'
    elif strict:label='通过'
    elif landed:label='已放稳 · 末帧开度不足' if lifted else '已放稳 · 抬升未达标'
    elif not both.any():label='仅单指接触' if last is not None else '未接触'
    elif transported and not inside:label='落在贴纸外'
    elif not lifted:label='未有效抬起'
    elif not detached:label='仍有接触'
    elif not inside:label='落在贴纸外'
    else:label='未稳定落桌'
    air_dist=xy_error[:-1][raised]
    m.update(label=label,placed=landed,table_after_peak=returned,transported=transported,lifted=lifted,inside=inside,detached=detached,
        last_contact_s=last/20 if last is not None else None,contact_seconds=len(first)/20,
        last_contact_gap_mm=round(float(d['state'][last,13]),2) if last is not None else None,
        last_contact_height_mm=round(float(lift[last]),2) if last is not None else None,
        last_contact_error_mm=round(float(xy_error[last]),2) if last is not None else None,
        final_pad_center_z_mm=round(float(d['tips'][-1,2]*1000),1),
        over_target_airborne=bool(len(air_dist) and air_dist.min()<=50),
        max_post_contact_gap_mm=round(float(d['state'][last+1:,13].max()),2) if last is not None and last<n-1 else None)
    return m

def video(folder):
    rgb=np.load(folder/'rgb.npy',mmap_mode='r')
    assert rgb.dtype==np.uint8 and rgb.shape[1:]==(2,160,256,3)
    assert np.ptp(rgb,axis=(2,3,4)).min()>15
    if (folder/'views.mp4').exists() and (folder/'start.png').exists():return
    args=['ffmpeg','-nostdin','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','512x160','-r','20','-i','pipe:0']
    def frame(pair):return np.concatenate(pair,axis=1).tobytes()
    subprocess.run(args+['-frames:v','1','-threads','1',str(folder/'start.png')],input=frame(rgb[0]),check=True)
    proc=subprocess.Popen(args+['-an','-vf','scale=1024:320:flags=lanczos','-threads','2','-c:v','libx264','-preset','fast',
        '-crf','17','-pix_fmt','yuv420p','-movflags','+faststart',str(folder/'views.tmp.mp4')],stdin=subprocess.PIPE)
    for pair in rgb:proc.stdin.write(frame(pair))
    proc.stdin.close()
    if proc.wait():raise RuntimeError('Camera movie export failed')
    (folder/'views.tmp.mp4').replace(folder/'views.mp4')

def folder_for(i):return OUT/f'episode_{i:03}'
def gather():
    rows=[]
    for i in IDS:
        f=folder_for(i)
        if not (f/'score.json').exists():continue
        row=audit(f)
        print(i,row['label'],row['center_error_mm'],row['held_lift_steps'],row['last_gap_mm'],row['last_contact_s'],flush=True)
        rows.append(row)
        video(f)
    return rows

def main():
    rows=gather()
    assert len(rows)==len(IDS)==len(set(r['session'] for r in rows))==10
    for r in rows:
        folder=folder_for(r['id'])
        d=np.load(folder/'rollout.npz')
        t=np.linalg.norm(d['tips'][:,:2]*1000-[205,-272],axis=1)
        r['min_tip_to_goal_xy_after_6_5s_mm']=round(float(t[130:].min()),2) if len(t)>130 else None
        r['video']=f"{folder.name}/views.mp4"
        r['poster']=f"{folder.name}/start.png"
        r['pose_name']=ZH[r['kind']]
        if r['placed']:
            r['label']='已放稳'
        elif r['label']=='未有效抬起':
            r['label']='双指短暂接触' if r['both_steps']<=4 else '未抬起'
        pred=read(ROOT/f"data/episode_{r['id']:03d}/episode.json")
        assert pred['task']==r['task'] and pred['split']==SPLIT and r['start_shift_mm']<5
    count=lambda k: sum(bool(r[k]) for r in rows)
    stats=dict(episodes=len(rows),placed=count('placed'),strict=count('success'),transported=count('transported'),
               lifted_55mm=count('lifted'),any_contact=count('one_or_more_steps'),both_contact=count('both_steps'),
               blocked=count('blocked'),pad_hit_table=count('contact_table'),left_contact=count('left_contact'),
               control_points=sum(r['steps'] for r in rows),physics_steps=sum(r['physics_steps'] for r in rows),
               queries=sum(r['queries'] for r in rows),minimum_table_and_interarm_mm=np.min([r['min_clearance_mm'] for r in rows],0).tolist(),
               closest_tip_xy_worst_mm=max(r['min_tip_to_goal_xy_after_6_5s_mm'] for r in rows))
    payload=dict(stats=stats,rows=rows,notes=[
        'Same ten validation episodes used for checkpoint selection. One live trial per episode.',
        'Strict success uses unmodified single.score. Placement-only audit added after observing a scoring mismatch.',
        'Placement requires final center within 50 mm, table contact after peak height, bottom within 4 mm, stable and no pad contact for last 0.5 s, no safety violations.',
        'No demonstration, object coordinates, ground-truth pose or contact state is passed to the policy.'])
    subtitle='五种初始姿态各两条，每个起点只运行一次。这 10 条轨迹也用于训练期间选模，结果仅代表本次仿真。'
    if SPLIT=='train':
        payload['notes'][0]='Ten in-sample starts chosen by initial pose and nearest xy before evaluation. One live trial each.'
        payload['pairs']=read(OUT/'pairs.json')
        subtitle='训练集复测 · 从 90 条训练轨迹中按姿态和起点距离选择 10 条，每种姿态两条。每个起点运行一次。'
    (OUT/'summary.json').write_text(json.dumps(payload,ensure_ascii=False,allow_nan=False,indent=2)+'\n')
    print('AUDITED',stats)
    first=next((r for r in rows if r['placed']),rows[0])
    report='''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>右臂抓取闭环验证 · SmolVLA</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f5f8;color:#172f46;font:15px/1.55 system-ui,"Noto Sans CJK SC",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1064px;margin:23px auto;padding:0 20px 18px}header{border-bottom:2px solid #193d60;padding-bottom:12px}
h1{font-size:27px;margin:6px 0}h2{font-size:18px;margin:18px 0 8px}p{margin:4px 0;color:#465c72}b{color:#096954}a,button{color:#185c98}
video{width:100%;border-radius:8px;background:#152434;display:block;aspect-ratio:3.2}
#headline{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:4px;margin:15px 0 7px}
#headline strong{font-size:17px}small,aside{font-size:13px;color:#465e76}aside{margin:6px 0 10px}
.sheet{background:white;overflow:auto;border:1px solid #d8e2eb;border-radius:10px}table{border-collapse:collapse;width:100%;white-space:nowrap}
td,th{padding:6px 13px;text-align:right}td:first-child,th:first-child,td:nth-child(2),th:nth-child(2){text-align:left}th{font-size:13px;color:#375670;background:#e4edf6}
tr+tr td{border-top:1px solid #e3e9f0}tr.active{background:#e4f1fc;box-shadow:inset 4px 0 #1965a3}tbody tr{cursor:pointer}tbody tr:hover{background:#edf5fa}
button{background:transparent;border:0;padding:0;font:inherit;font-weight:600;cursor:pointer}button:hover{text-decoration:underline}
#note{margin-top:8px}footer{margin-top:14px;border-top:1px solid #cfdae3;padding-top:10px;font-size:13px}
@media(max-width:650px){main{padding:0 11px}h1{font-size:22px}td,th{padding:7px 10px}}
</style><main><header><b>CGXi　/　Isaac Sim　/　SmolVLA 第 12 轮</b>
<h1>右臂将奶娃放到蓝色贴纸上</h1>'''
    report+=f'''<p><b>实际放稳 {stats["placed"]} / 10</b>　原采集脚本通过 {stats["strict"]} / 10　净距拦截 {stats["blocked"]} / 10</p>
<p>{subtitle}</p></header>
<div id="headline"><strong id="title"></strong><small>左侧为固定顶视，右侧为随动腕视　·　<a id="direct" href="{first['video']}">打开视频</a></small></div>
<video controls playsinline preload="metadata" id="movie" poster="{first['poster']}" src="{first['video']}"></video>
<p id="note"></p><h2>选择任一行查看双视角回放</h2>
<div class="sheet"><table><thead><tr><th>编号与姿态</th><th>结果</th><th>双指接触时间 (s)</th><th>最大抬升 (mm)</th><th>终点偏差 (mm)</th><th>末帧开度 (mm)</th><th>严格通过</th></tr></thead><tbody>'''
    for r in rows:
        label=html.escape(r['label'])
        if r['placed']:label='<b>'+label+'</b>'
        report+=f'''<tr data-id="{r["id"]}"><td><button>▶　{r["id"]:03d}　{r["pose_name"]}</button></td><td>{label}</td>
<td>{r["both_steps"]/20:.2f}</td><td>{r["lift_mm"]:.1f}</td><td>{r["center_error_mm"]:.1f}</td>
<td>{r["last_gap_mm"]:.1f}</td><td>{"是" if r["success"] else "否"}</td></tr>'''
    report+='''</tbody></table></div>
<aside>终点偏差为玩偶身体中心投影到贴纸圆心的距离。双指接触按最近 65 毫秒内的物理接触统计，时长为 20 Hz 采样的累计值。最大抬升为身体中心相对起点的最高增量。</aside>
<h2>为何两种评分不同</h2>
<p>原采集脚本要求双指接触并抬升超过 55 毫米至少 4 个控制点，落桌稳定，末帧开度大于 140 毫米，中心落在半径 50 毫米的贴纸内。所有原始判定均保存在各条记录的 score.json。</p>
<p>复核时另统计实际放稳。要求玩偶抬升峰值后有桌面接触，底部与桌面相差小于 4 毫米，最后半秒稳定且与夹爪无接触，中心进入贴纸，无净距或碰桌违规。此项不限制抬升高度、末帧开度或最终朝向。</p>
<h2>运行设置</h2>
<p>模型接收顶部和右腕 RGB、右臂六关节及夹爪实测开度、只含姿态与任务的英文提示。场景用初始坐标摆放玩偶，运行时物体位姿和接触仅用于记录与评分。没有读取示范动作。</p>
<p>每轮仿真 18 秒。每 0.5 秒用两对固定的正负高斯噪声采样 4 次并平均。对 50 点预测整段预检后，执行前 10 点再观测。控制 20 Hz，物理反馈 240 Hz，渲染 60 Hz，抓力设为 20%。沿用项目净距保护。所有视频均来自当前仿真。</p>
<footer><a href="summary.json">下载逐条统计</a>　·　<a href="../extension/report.html">查看离线训练曲线</a></footer></main>
<script>
const rows='''+json.dumps(rows,ensure_ascii=False).replace('</','<\\/')+''';
const el=s=>document.getElementById(s);
function select(id,play){
 const r=rows.find(r=>r.id===id); if(!r)return;
 const v=el('movie');
 if(play){v.pause();v.poster=r.poster;v.src=r.video;v.load();v.play().catch(()=>{});}
 el('direct').href=r.video;
 el('title').textContent=String(id).padStart(3,'0')+'　'+r.pose_name+'　·　'+r.label;
 const note=r.placed?'已与夹爪分离，终点偏差 '+r.center_error_mm.toFixed(1)+' 毫米。'+(r.lifted?'':'抬升未达 55 毫米，')+'末帧开度 '+r.last_gap_mm.toFixed(1)+' 毫米。':'最大抬升 '+r.lift_mm.toFixed(1)+' 毫米，终点偏差 '+r.center_error_mm.toFixed(1)+' 毫米。';
 el('note').textContent=note+'　'+r.task_zh;
 document.querySelectorAll('tbody tr').forEach(tr=>tr.classList.toggle('active',+tr.dataset.id===id));
}
document.querySelectorAll('tbody tr').forEach(tr=>tr.onclick=()=>select(+tr.dataset.id,true));
select('''+str(first['id'])+''',false);
</script></html>'''
    if SPLIT=='train':
        from training_cases import comparison
        report=report.replace('<h2>为何两种评分不同</h2>',comparison(payload)+'<h2>两种评分的区别</h2>')
    (OUT/'report.html').write_text(report)
if __name__=='__main__':main()
