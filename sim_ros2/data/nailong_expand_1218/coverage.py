from pathlib import Path
import json
import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt, font_manager
from matplotlib.lines import Line2D
import numpy as np
fp='/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
font_manager.fontManager.addfont(fp)
plt.rcParams.update({'font.family':font_manager.FontProperties(fname=fp).get_name(),'axes.unicode_minus':False,'text.color':'#173249','font.size':11})
root=Path('out')
poses=json.loads((root/'simulation/beam_camera_200/poses.json').read_text())['poses']
valid=json.loads((root/'gr00t/data/validation/meta/source_ids.json').read_text())
cases=json.loads(Path('../nailong_rank_1218/layout.json').read_text())['cases']
navy='#12334b';teal='#007769';grey='#8b9dac';gold='#be5913';purple='#8759ae';grid='#e3e9ee'
fig,axes=plt.subplots(1,4,figsize=(13.2,7.9),dpi=125,facecolor='#ffffff',sharey=True)
fig.subplots_adjust(left=.085,right=.965,bottom=.16,top=.76,wspace=.21)
def cap(x,y,s,sz=11,col=navy,bold=False,ha='left'):
 fig.text(x,y,s,fontsize=sz,color=col,weight='bold' if bold else 'normal',va='center',ha=ha)
cap(.055,.95,'C6    /    GR00T N1.7     ·     ISAAC SIM',10,teal,True)
cap(.945,.95,'训练 190 条     /     验证 10 条     /     闭环测试 12 个保留位置',10,navy,False,'right')
cap(.055,.888,'新增 100 条抓放示范的位置和朝向',20,navy,True)
cap(.055,.833,'横向和向内距离均以原起点为零点。短线沿玩偶头脚方向，和桌前沿的夹角在 ±15° 内。',11,'#53687b')
def line(ax,p,c,lw,marker):
 x,y=p['dx_mm'],p['inward_mm']
 d=np.deg2rad(p['edge_deg'])
 dx,dy=np.cos(d)*3.4,np.sin(d)*3.4
 ax.plot([x-dx,x+dx],[y-dy,y+dy],c=c,lw=lw,solid_capstyle='round')
 ax.scatter(x,y,s=22 if marker=='o' else 38,marker=marker,facecolor=c,edgecolor=c,linewidth=.65,zorder=4)
for ax,(f,h) in zip(axes,[('down','left'),('down','right'),('up','left'),('up','right')]):
 good=lambda p:p['face']==f and p['head']==h
 sel=list(filter(good,poses));ev=list(filter(good,cases))
 ax.set_title(('俯卧' if f=='down' else '仰卧')+' · 头朝'+('左' if h=='left' else '右')+'    +'+str(sum(p['id']>100 for p in sel)),fontsize=12,pad=12,color=navy,weight='bold')
 ax.set(xlim=(-46,46),ylim=(-5,165),xticks=[-40,-20,0,20,40],yticks=[0,20,40,60,80,100,120,140,160])
 ax.set_aspect('equal',adjustable='box')
 ax.set_axisbelow(True);ax.set_facecolor('#f9fbfc')
 ax.grid(color=grid,lw=.75)
 ax.tick_params(length=0,colors='#53687b',labelsize=9,pad=5)
 for sp in ax.spines.values():sp.set_visible(False)
 for p in sel:
    if p['id'] in valid:line(ax,p,purple,1.5,'D')
    elif p['id']>100:line(ax,p,teal,2.0,'o')
    else:line(ax,p,grey,1.45,'o')
 for p in ev:
    x,y=p['dx_mm'],p['inward_mm']
    ax.scatter(x,y,s=78,marker='o',facecolor='white',edgecolor=gold,lw=1.7,zorder=6)
    ax.text(x,y,f"{p['id']}",ha='center',va='center',c=gold,fontsize=6,zorder=7,weight='bold')
 ax.set_xlabel('横向（mm）',fontsize=10,labelpad=6)
axes[0].set_ylabel('向内（mm）',fontsize=11,labelpad=7)
marks=[Line2D([],[],marker=m,color=c,lw=0 if i==3 else 2,markerfacecolor='white' if i==3 else c,markersize=8 if i==3 else 6,label=lab) for i,(lab,m,c) in enumerate([('原训练位置','o',grey),('新增训练位置','o',teal),('原验证位置','D',purple),('闭环测试位置及编号','o',gold)])]
fig.legend(handles=marks,loc='lower center',ncol=4,frameon=False,bbox_to_anchor=(.5,.03),fontsize=11)
fig.savefig(root/'coverage.png')

