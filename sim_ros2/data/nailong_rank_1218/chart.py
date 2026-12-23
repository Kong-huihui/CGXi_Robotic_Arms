from pathlib import Path
import json, numpy as np
import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt, font_manager
from matplotlib.patches import Rectangle, FancyBboxPatch
fp='/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
font_manager.fontManager.addfont(fp)
plt.rcParams.update({'font.family':font_manager.FontProperties(fname=fp).get_name(),'axes.unicode_minus':False,'text.color':'#173249','font.size':12})
data=json.loads(Path('compare.json').read_text())
rank=sorted(data['models'],key=lambda m:m['step'])
best=max(data['models'],key=lambda m:m['placed'])
records=data['records']
fig=plt.figure(figsize=(14.5,7.9),dpi=130,facecolor='white')
ax=fig.add_axes([0,0,1,1])
ax.set(xlim=(0,1450),ylim=(790,0))
ax.set_axis_off()
def label(x,y,t,size=12,color='#173249',align='left',bold=False):
    ax.text(x,y,t,size=size,color=color,ha=align,va='center',weight=('bold' if bold else 'normal'))
def rect(x,y,w,h,c,r=4):
    ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle=f"round,pad=0,rounding_size={r}",fc=c,ec='none'))
teal='#037b71';sea='#112f48';muted='#546b7e';grey='#e7edf3';gold='#96501d'
label(52,42,'C6    /    GR00T N1.7     ·     ISAAC SIM 5.1',11,teal,bold=True)
label(1398,42,'12 个未见位置    ×    2 个随机种子    ×    '+str(len(rank))+' 个检查点',11,muted,'right')
label(52,98,'各轮微调后的奶龙抓放表现',23,sea,bold=True)
label(52,149,'每个检查点测试 24 次。落纸要求先夹起，再松开，最后玩偶中心位于白纸范围内。',12,muted)
label(54,213,'轮数',12,muted)
label(133,213,'检查点',12,muted)
label(243,213,'落纸次数',12,muted)
label(640,213,'精度达标',12,muted,'center')
label(752,213,'接触异常',12,muted,'center')
label(860,170,'逐位置落纸次数',12,sea,bold=True)
for k,(text,col) in enumerate([('0 次',grey),('1 次','#f8deb0'),('2 次',teal)]):
    rect(1164+k*81,161,18,18,col)
    label(1189+k*81,170,text,10,muted)
for j in range(12):
    x=858+43*j+16*(j>=4)
    label(x+18,213,f'{j+1:02}',10,muted,'center')
for k,m in enumerate(rank):
    y=260+k*53
    if m['step']==best['step']:rect(33,y-24,1382,48,'#e6f6f1')
    label(54,y,f"{m['epoch']:.1f}",13,sea)
    label(133,y,str(m['step']),13,sea)
    rect(243,y-8,293,16,grey)
    if m['placed']:rect(243,y-8,293*m['placed']/24,16,teal)
    label(575,y,str(m['placed']),14,teal,'right',True)
    label(640,y,str(m['precise']),13,sea,'center')
    label(752,y,str(m['flags']),13,sea,'center')
    for j in range(12):
        n=sum(row['placed'] for row in records if row['scene']==j+1 and row['step']==m['step'])
        x=858+43*j+16*(j>=4)
        rect(x,y-18,36,36,[grey,'#f8deb0',teal][n])
        label(x+18,y,str(n),11,[muted,gold,'white'][n],'center')
ax.plot([1035,1035],[199,658],color='#bcc9d2',lw=.9)
ax.plot([51,1398],[681,681],color='#d1dce2',lw=.95)
label(53,713,'精度达标要求落纸后中心误差 ≤5 mm 且姿态变化 ≤2°。接触异常单独计数，与落纸成功可同时发生。',11,muted)
label(53,750,'01–04 为原有位置，绝对倾角 0–9°。05–12 为新增位置，绝对倾角 14–15°。底色高亮表示落纸次数最多。',11,muted)
fig.savefig('comparison.png')
plt.close(fig)

