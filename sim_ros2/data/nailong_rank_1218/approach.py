import numpy as np, json, csv, math
from scipy.spatial.transform import Rotation
from pathlib import Path
base=Path('../c6_nailong_20261217')
cases=json.load(open('layout.json'))['cases']
offsets=np.array(json.load(open('tip_offsets.json')))[:,:3]
def read_record(seed,j=11,step=16077):
    d=np.load(f'm{step}_{seed}/results.npz')
    ix=[list(d['links']).index('RightArm/AG105_'+s+'Pad') for s in ('Left','Right')]
    plates=d['arm'][:,j,:,:][:,ix]
    tip=(plates[:,:,:3]+Rotation.from_quat(plates[:,:,3:].reshape(-1,4)).apply(np.tile(offsets,(len(plates),1))).reshape(-1,2,3)).mean(axis=1)*1000
    np.testing.assert_allclose(tip[0],[-30,-338,1020],atol=.1)
    gap=(np.linalg.norm(plates[:,0,:3]-plates[:,1,:3],axis=1)-.015)*1000
    np.testing.assert_allclose(gap[::3],d['state'][:,j,6],atol=.002)
    return tip,gap,d['pose'][:,j,:3]*1000,d['log'][:,j]
ref=json.load(open(base/'simulation/pick_100/96.json'))
pick=np.array(ref['pick_mm'])+[-1,9,0]

train=json.load(open(base/'gr00t/data/train/meta/source_ids.json'))
poses=[r for r in csv.DictReader(open(base/'simulation/beam_camera_100/poses.csv')) if int(r['id']) in train]
out=[]
for j,c in enumerate(cases):
    cand=[p for p in poses if p['face']==c['face'] and p['head']==c['head']]
    def dist(p):
        return math.hypot(c['x_mm']-float(p['x_mm']),c['y_mm']-float(p['y_mm']))
    near=min(cand,key=dist)
    q=json.load(open(base/'simulation/pick_100'/(near['usd'][:-4]+'json')))
    angle=math.radians(c['edge_deg']-float(near['edge_deg']))
    target=np.array([c['x_mm'],c['y_mm'],847.])+Rotation.from_rotvec([0,0,angle]).apply(np.subtract(q['pick_mm'],q['start_mm']))
    if j==11:
        np.testing.assert_allclose(target,pick)
        assert int(near['id'])==96 and angle==0
    for seed in [42,99]:
        r=json.load(open(f'm16077_{seed}/summary.json'))[j]
        tip,gap,pose,log=read_record(seed,j)
        k=np.flatnonzero(gap<90)[0]
        b=tip[k]-target
        d=np.linalg.norm(b[:2])
        out.append(dict(scene=c['id'],seed=seed,train_id=int(near['id']),distance_mm=round(dist(near),2),yaw_adjust_deg=round(math.degrees(angle),2),held=r['held'],placed=r['center_on_paper_and_released'],gap_cross_s=round(k/60,3),gap_mm=round(float(gap[k]),2),delta_x_mm=round(b[0],2),delta_y_mm=round(b[1],2),delta_z_mm=round(b[2],2),planar_mm=round(d,2),toy_motion_mm=round(float(np.linalg.norm((pose[k]-pose[0])[:2])),2),lift_mm=r['max_lift_mm']))
        row=out[-1]
        row['cross_in_25_1s']=bool(k<=25.1*60)
        if not row['cross_in_25_1s']:
            for key in ('gap_cross_s','gap_mm','delta_x_mm','delta_y_mm','delta_z_mm','planar_mm','toy_motion_mm'):
                row[key]=None
with open('approach.csv','w') as f:
    w=csv.DictWriter(f,fieldnames=list(out[0]))
    w.writeheader()
    w.writerows(out)
for held in [True,False]:
    a=[row for row in out if row['held']==held and row['cross_in_25_1s']]
    print('held',held,'n',len(a),'xy',np.median([x['planar_mm'] for x in a]),'abs(z)',np.median([abs(x['delta_z_mm']) for x in a]))
import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt, font_manager
fp='/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
font_manager.fontManager.addfont(fp)
plt.rcParams.update({'font.family':font_manager.FontProperties(fname=fp).get_name(),'axes.unicode_minus':False,'text.color':'#173249','font.size':11})
navy='#15304b';teal='#007c70';gold='#b25318';muted='#546b7e';grid='#e1e9ee'
fig=plt.figure(figsize=(12,7.65),dpi=128,facecolor='white')
def caption(x,y,s,sz=11,col=navy,bold=False,ha='left'):
    fig.text(x,y,s,fontsize=sz,color=col,weight='bold' if bold else 'normal',va='center',ha=ha)
caption(.06,.947,'C6    /    GR00T N1.7     ·     第 16077 步',10,teal,True)
caption(.94,.947,'位置 12    /    俯卧、头朝左、+15°    /    横向 −10 mm，向内 159 mm',10,muted,ha='right')
caption(.06,.88,'第 12 号位置的两次抓取，闭爪时指尖都偏高',20,navy,True)
caption(.06,.817,'对照训练场景 96，朝向和倾角相同。将示范抓点横向移 −1 mm、向内移 9 mm，与测试位置对齐。',11,muted)
def axes(x,title,ylim,yticks):
    ax=fig.add_axes([x,.419,.389,.259])
    ax.set_xlim(10,25.1)
    ax.set_title(title+'  (mm)',loc='left',pad=15,fontsize=12,weight='bold',color=navy)
    ax.set_ylim(*ylim)
    ax.set_yticks(yticks)
    ax.set_xticks([10,13,16,19,22,25])
    ax.grid(axis='y',color=grid,linewidth=.9)
    ax.tick_params(axis='both',length=0,pad=6,labelsize=9.5,colors=muted)
    for sp in ax.spines.values():sp.set_visible(False)
    return ax
left=axes(.09,'指尖中点相对示范抓点的高度',(-5,90),[0,20,40,60,80])
right=axes(.55,'夹爪开度',(48,135),[60,75,90,105,120])
t=np.array([p['issue_ms'] for p in ref['points']])/1000
z=np.array([p['tip_world_mm'][2] for p in ref['points']])-pick[2]
g=np.array([p['gap_mm'] for p in ref['points']])
for ax,y in [(left,z),(right,g)]:
    ax.plot(t,y,lw=1.7,c=muted,ls='--',label='示范计划 96')
    ax.set_xlabel('仿真时间（秒）',fontsize=10,color=muted,labelpad=7)
right.axhline(90,c=muted,lw=.9,ls=':',zorder=0)
for seed,col in [(42,teal),(99,gold)]:
    tip,gap,pose,log=read_record(seed)
    k=np.flatnonzero(gap<90)[0]
    for ax,y in [(left,tip[:,2]-pick[2]),(right,gap)]:
        ax.plot(np.arange(len(y))/60,y,lw=1.9,c=col,label='种子 '+str(seed))
        ax.scatter(k/60,y[k],s=41,c=col,edgecolor='white',lw=.9,zorder=4)
        ax.vlines(k/60,ax.get_ylim()[0],y[k],colors=col,lw=.8,alpha=.45,linestyles='dotted')
    left.text(k/60-.6 if seed==42 else k/60+.6,tip[k,2]-pick[2]+5 if seed==42 else tip[k,2]-pick[2]-7,
              f"+{tip[k,2]-pick[2]:.1f}",fontsize=10,c=col,ha='right' if seed==42 else 'left')
left.legend(loc='upper left',ncol=1,fontsize=9,bbox_to_anchor=(.22,1.0),frameon=False)
right.text(24.85,93,'90 mm',ha='right',fontsize=9,c=muted)
xx=[.06,.285,.5,.702,.9]
for x,s in zip(xx,['试验','首次收至 90 mm','水平偏差','高度偏差','玩偶最高抬升']):
    caption(x,.269,s,10,muted,False,'left' if x==.06 else 'center')
for i,r in enumerate(out[-2:]):
    assert r['scene']==12
    for x,s in zip(xx,[f"种子 {r['seed']}",f"{r['gap_cross_s']:.2f} s",f"{r['planar_mm']:.1f} mm",f"+{r['delta_z_mm']:.1f} mm",f"{r['lift_mm']:.1f} mm"]):
        caption(x,.223-i*.047,s,11,[teal,gold][i] if x==.06 else navy,x==.06,'left' if x==.06 else 'center')
caption(.06,.103,'圆点表示实际开度首次小于 90 mm 的采样帧。高度取两个金属指尖的中点，虚线代表示范计划的目标值。',10,muted)
caption(.06,.062,'两次都未达到 15 mm 的稳抓抬升要求。位置、角度和时序可能共同影响结果，图中的偏差仅用于定位问题。',10,muted)
fig.savefig('approach.png')
plt.close(fig)

