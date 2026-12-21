"""Local collection display. Does not open the robot or issue controller commands."""
from pathlib import Path
import json,time,os,sys,tkinter as tk
from tkinter import ttk
from PIL import Image,ImageTk
root=Path(sys.argv[1]).resolve()
run=tk.Tk()
run.title('奶龙 · 双视角真机采集')
run.configure(bg='#101926')
run.geometry('+54+60')
run.resizable(False,False)
def txt(label,size,color='#F3F7FF',**kw):
    v=tk.Label(run,text=label,font=('Noto Sans CJK SC',size,'bold'),fg=color,bg='#101926',anchor='w',**kw)
    v.pack(fill='x',padx=22,pady=3)
    return v
title=txt('C6   /   奶龙抓放                                      双路 RGB    ·    本机保存',15,'#9fb7d5')
count=txt('准备采集',20)
msg=txt('右臂已回起点，请等待状态更新。',13,'#7cdfc4')
images=tk.Frame(run,bg='#101926');images.pack(padx=15,pady=9)
views=[]
for i,k in enumerate(['横梁','右腕']):
    tk.Label(images,text=k+'   /   预览',fg='#a8bad1',bg='#101926',font=('Noto Sans CJK SC',11)).grid(column=i,row=0,sticky='w',padx=8)
    v=tk.Label(images,bg='#1b2e44')
    v.grid(column=i,row=1,padx=6)
    views.append(v)
bar=ttk.Progressbar(run,length=850,maximum=766)
bar.pack(padx=22,pady=5,fill='x')
detail=txt('',11,'#ACC5DE',width=78)
line=tk.Frame(run,bg='#101926');line.pack(fill='x',padx=22,pady=10)
stage={'nonce':None,'start':None}
phases={'settle':'起点静置','approach':'接近奶龙','descend':'下探','close':'闭爪','grip':'持物回读','lift':'上提','carry':'搬运','lower':'下放','open':'松爪','retreat':'空爪撤离','rest':'空爪停留','recover':'空爪回起点','done':'核验停稳'}
def state():
    return json.loads((root/'panel.json').read_text())
def trial(st):
    return Path(st['folder']).name.startswith('trial.') and not st.get('preview_only')
def start(nonce,folder):
    st=state()
    if (st['mode']!='waiting' or not nonce or st.get('nonce')!=nonce or stage['nonce']!=nonce
            or st['folder']!=folder or (root/'stop.request').exists() or (root/'panel.closed').exists()):return
    if trial(st):
        job=Path(folder)
        if ((job/'stop.request').exists() or (job/'camera.failed').exists() or
                not (job/'camera.ready').exists() or not (job/'observing').exists()
                or (job/'token').read_text().strip()!=nonce):return
    f=root/('start-'+st['nonce'])
    try:f.touch(exist_ok=False)
    except FileExistsError:pass
    stage['nonce']=None
    if stage['start']:stage['start'].configure(state='disabled')
def stop():
    (root/'stop.request').touch()
    if stage['start']:stage['start'].configure(state='disabled')
def close():
    if state()['mode'] in ('moving','planning'):
        stop()
    else:
        (root/'panel.closed').touch()
        run.destroy()
run.protocol('WM_DELETE_WINDOW',close)
halt=tk.Button(line,text='停止',command=stop,bg='#a4293d',fg='white',activebackground='#cf3954',width=17,font=('Noto Sans CJK SC',15,'bold'))
halt.pack(side='right')
notice=txt('',11,'#e4d4ae')
tk.Frame(run,height=10,bg='#101926').pack()
mt={}
def draw():
    try:
        st=state()
        mode=st['mode'];d=root/st['folder']
        n=st['count']
        stopreq=(root/'stop.request').exists()
        preview=mode=='preview' or (mode=='paused' and st.get('preview_only',False))
        waiting=mode=='waiting' and not (root/('start-'+st.get('nonce',''))).exists() and not stopreq
        if trial(st) and (d/'stop.request').exists():waiting=False
        if stage['start'] is not None and stage['nonce']!=st.get('nonce'):
            stage['start'].destroy()
            stage['start']=None
        stage['nonce']=st.get('nonce') if waiting else None
        active=mode=='moving'
        header=st['label']
        hint=st.get('detail','')
        bar['value']=0
        if active and (d/'move/progress.json').exists():
            p=json.loads((d/'move/progress.json').read_text())
            header=phases[p['phase']]+'   ·   请勿伸入工作区'
            bar['maximum']=1028 if trial(st) else 766
            bar['value']=min(bar['maximum'],p['frame'])
            hint=f"轨迹点 {p['frame']}     夹爪 {p['gap']:.1f} mm      "+('持物' if p['held'] else '未报告持物')+'      2 倍速   /   20 Hz'
        if mode=='waiting' and not waiting:header='已收到开始请求，请保持工作区无人伸入'
        if stopreq and not (preview and mode=='paused'):header='已请求停止预览' if preview else '已请求停止，请等待停稳核验'
        title.configure(text='C6   /   连续摆位                                     双路预览    ·    不录制' if preview else 'C6   /   奶龙抓放                                      双路 RGB    ·    本机')
        if trial(st) and waiting:header='等监护人在区外启动本轮'
        collecting=root.name.startswith('collect_')
        count.configure(text=('只读   ·   ' if preview else '监护试抓   ·   ' if trial(st) and not collecting else f'已收录 {n:02d} / 30     ·     ')+header)
        notice.configure(text='只做定位与规划，机械臂和夹爪无动作指令。' if preview else
                         '监护人请直接观察工位，所有人离开运动区后再启动。紧急情况用现场急停。' if trial(st) and waiting else
                         '手撤出后点开始，运行期间不要伸入。紧急情况用现场急停。' if waiting else
                         '运行期间不要伸入。紧急情况用现场急停。')
        halt.configure(text='停止预览' if preview else '停止',state='disabled' if preview and mode=='paused' else 'normal')
        msg.configure(text=st['message'] if waiting or mode!='waiting' else '准备定位和规划',fg='#63ebbd' if waiting or mode=='done' else '#ffbc78')
        detail.configure(text=hint)
        # Bind the actual widget to one job, even across mouse-down / release.
        if waiting:
            if stage['start'] is None:
                stage['start']=tk.Button(line,bg='#3ad5ae',fg='#091827',activebackground='#5de4bf',
                    font=('Noto Sans CJK SC',15,'bold'),width=30,takefocus=False,
                    command=lambda key=st['nonce'],folder=st['folder']:start(key,folder))
                stage['start'].pack(side='left',fill='x',expand=True,padx=(0,12))
            stage['start'].configure(text='监护人确认已清场，启动本轮' if trial(st) else f'手已撤出，开始第 {n+1} 条',state='normal')
        elif stage['start'] is not None:
            stage['start'].destroy()
            stage['start']=None
        for v,k in zip(views,['beam','right_wrist']):
            path=d/(k+'.png')
            if not path.exists():path=d/(k+'_site.png')
            if not path.exists():path=root/'probe'/(k+'.png')
            stamp=(path,path.stat().st_mtime_ns)
            if mt.get(k)!=stamp:
                with Image.open(path) as im:v.img=ImageTk.PhotoImage(im.resize((424,240)))
                v.configure(image=v.img)
                mt[k]=stamp
    except (OSError,ValueError,KeyError):pass
    run.after(140,draw)
run.after(0,draw)
run.mainloop()
