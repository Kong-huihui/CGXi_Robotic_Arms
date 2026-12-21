import sys,os,subprocess,json,time,uuid,select
from pathlib import Path
root=Path(os.environ['DATA'])
count=json.loads((root/'panel.json').read_text())['count']
job=Path.cwd()
p=job/'move'
token=(job/'token').read_text().strip()
request=json.loads((job/'request.json').read_text())
regrip=request.get('regrip_once',False)
episode=request.get('episode')
def panel(mode,label,msg,detail):
    if episode:
        detail=f'本机采集 {episode}/30  ·  双路 RGB  ·  2 倍速  ·  20 Hz'
        if mode in ('waiting','moving'):
            label=f'第 {episode} 条 · 双视角采集'
    st=dict(mode=mode,label=label,message=msg,detail=detail,folder=str(job),count=count,nonce=token if mode=='waiting' else uuid.uuid4().hex)
    t=root/'panel.tmp'
    t.write_text(json.dumps(st,ensure_ascii=False))
    t.replace(root/'panel.json')
def times():
    return json.loads((p/'times.json').read_text()) if (p/'times.json').exists() else {}
import signal,sigrec
def stop(*_):
    (job/'stop.request').touch()
signal.signal(signal.SIGTERM,stop)
sigrec.install(job/'launcher.signal')
(job/'launcher.pid').write_text(str(os.getpid()))
watch=select.poll()
watch.register(os.pidfd_open(int(os.environ['OBSERVER_PID'])),select.POLLIN)
started=time.monotonic()
with (job/'execution.log').open('x') as f:
    proc=subprocess.Popen(['bash','bridge.sh',str(job),'move'],stdout=f,stderr=subprocess.STDOUT)
    while proc.poll() is None:
        if watch.poll(20):
            stop()
            break
        if times() and (job/'observing').exists():break
    if times() and proc.poll() is None and not (job/'stop.request').exists():
        scan=json.loads((job/'live-scan.json').read_text())
        timing=json.loads((job/'preparation.json').read_text())['timing_s']
        panel('waiting','单次试抓 · 不录制','手撤出后点绿色按钮。原位继续闭合，确认夹住才上提。' if regrip else '摆位已锁定，手撤出后点绿色按钮。本次只试抓一次。','批量采集仍暂停  ·  2 倍速  ·  20 Hz')
        timing.update(ready_wall=time.time(), launcher=time.monotonic()-started,
                      scan_to_ready=time.monotonic()-scan['started_monotonic'])
        (job/'ready.json').write_text(json.dumps(timing,indent=2))
        print('READY',timing,flush=True)
    while 'click' not in times() and proc.poll() is None:time.sleep(.04)
    if 'click' in times():
        panel('moving','单次试抓已启动','请勿伸入工作区。抓放后空爪回位。','2 倍速  ·  20 Hz  ·  本次不录制')
        print('STARTED',times(),flush=True)
    if regrip:
        while proc.poll() is None and not (p/'regrip_watch.json').exists():
            if watch.poll(50):
                stop()
                break
        if proc.poll() is None and (p/'regrip_watch.json').exists():
            panel('moving','右臂已停稳 · 正核对夹持','请勿伸入，可能原位补夹一次。','不会继续搬运，按停止可取消未发出的补夹。')
    rc=proc.wait()
    print('END',rc,times(),flush=True)
    label='试抓已结束，正在核对' if rc==0 else '试抓中断，正在核对'
    if (p/'regrip_end.json').exists():
        label='正在独立核验夹持状态'
    panel('paused',label,'请等候停稳核验。','批量采集暂停  ·  本次不录制')
    sys.exit(rc)
