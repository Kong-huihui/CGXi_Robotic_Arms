"""Use the existing C6 console with a separate PRO 6000 management and 5G inference path."""
import http.client
import json, os, sys, threading, subprocess, time, secrets, signal
from pathlib import Path
import transport as net

HERE=Path(__file__).resolve().parent
FAST=HERE.parent
ROOT=FAST.parent
sys.path.insert(0,str(FAST))
import console as ui
from voice_panel import VoiceConsole
LABEL="5G · RTX PRO 6000 · 27B-RL"
PRO=next(v for v in ui.MODELS.values() if v[-1]==ui.RTX and v[0]==net.MODEL)
assert PRO[-1].root=='/home/data/yuzhuo/CGxi'
original_command=ui.ssh_command

def management(selection,port=net.LOCAL_PORT):
    if selection!=LABEL:raise ValueError('PRO 6000 only')
    args=original_command(selection)
    i=args.index('-L')
    del args[i:i+2]
    args[0:0]=['-oClearAllForwardings=yes','-oStrictHostKeyChecking=yes','-oConnectTimeout=8']
    # The original shell authenticates vLLM via stdin and owns its process group.
    # Run the 5G relay as a second child without the model's API key.
    marker='setsid ./server.sh bash'
    if args[-1].count(marker)!=1:raise RuntimeError('Update the console adapter before using this launcher')
    args[-1]=args[-1].replace(marker,
        'env -u VLLM_API_KEY python3 -Bu rua/accelerate/rua5g/transport.py --edge "$$" 9>&- &\n'
        'relay_pid=$!\n'
        'sleep .3\nkill -0 "$relay_pid" || exit 1\n'+marker)
    args[-1]=args[-1].replace('while kill -0 "$child" 2>/dev/null; do',
        'while kill -0 "$child" 2>/dev/null && kill -0 "$relay_pid" 2>/dev/null; do')
    args[-1]=args[-1].replace('    trap \'\' HUP INT TERM',"""    trap '' HUP INT TERM
    if [ -n "${relay_pid:-}" ]; then
        kill -TERM "$relay_pid" 2>/dev/null || true
        wait "$relay_pid" 2>/dev/null || true
    fi""")
    return args

def configure():
    os.umask(0o077)
    os.chdir(ROOT)
    os.environ["PATH"]=str(HERE/"isolation")+os.pathsep+os.environ["PATH"]
    ui.MODELS={LABEL:PRO}
    ui.PORT=net.LOCAL_PORT
    ui.ssh_command=management

def expected_model(payload):
    try:
        return any(m.get('id')==net.MODEL for m in json.loads(payload)['data'])
    except (KeyError,TypeError,ValueError,AttributeError):
        return False

class FiveGConsole(VoiceConsole):
    relay=None
    def start_service(self):
        if self.service.state()!=ui.QProcess.NotRunning or self.in_task:return
        # Leave the local controls and microphone usable without a 5G attachment.
        self.release_relay()
        try:
            self.relay=net.frontend()
        except Exception as exc:
            self.status.setText('5G 未连接')
            self.append('5G',str(exc)+'\n检查基站、UE3 路由、证书和端口后重新点击启动推理。')
            return
        super().start_service()
    def release_relay(self):
        relay,self.relay=self.relay,None
        if relay:
            relay.shutdown()
            relay.server_close()
    def service_finished(self,*args):
        super().service_finished(*args)
        self.release_relay()
        if self.handsfree.isChecked():
            self.fault('推理服务结束，等待模型重新上线。')
    def service_error(self,*args):
        super().service_error(*args)
        if self.service.state()==ui.QProcess.NotRunning:self.release_relay()
    def stop_service(self):
        if self.handsfree.isChecked():
            self.fault('正在释放推理服务，收音暂停。')
        super().stop_service()
    def check_health(self):
        if self.service.state()!=ui.QProcess.Running or self.health_reply or self.stopping_service or not self.key:return
        if self.task.state()!=ui.QProcess.NotRunning:return
        req=ui.QNetworkRequest(ui.QUrl(f'http://127.0.0.1:{net.LOCAL_PORT}/v1/models'))
        req.setRawHeader(b'Authorization',b'Bearer '+self.key.encode('ascii'))
        r=self.http.get(req)
        r.rua_session=self.key
        r.rua_round=self.rounds
        self.health_reply=r
        r.finished.connect(self.health_done)
        timer=ui.QTimer(r)
        timer.setSingleShot(True)
        timer.timeout.connect(r.abort)
        timer.start(3000)
    def health_done(self):
        r=self.health_reply
        self.health_reply=None
        try:
            if r.rua_session!=self.key or self.in_task or r.rua_round!=self.rounds:return
            ok=(self.service.state()==ui.QProcess.Running and not self.stopping_service
                and r.error()==ui.QNetworkReply.NoError and expected_model(bytes(r.readAll())))
            if ok:
                self.health_at=time.monotonic()
                self.ready=True
                self.status.setText(LABEL+' 在线')
                self.send.setEnabled(self.can_send())
            elif self.ready:
                self.ready=False
                self.send.setEnabled(False)
                if self.handsfree.isChecked():self.fault('链路暂不可用，本句已丢弃。')
                self.status.setText("5G 推理路径不可用或模型不符")
        finally:r.deleteLater()

def run_gui(standby=False):
    app=ui.QApplication(sys.argv)
    window=FiveGConsole()
    window.setWindowTitle('CGxi C6 | Fast-RUA 27B | 5G | PRO 6000 | CM564')
    window.show()
    if standby:
        # Only load the model. The operator controls voice and every task.
        ui.QTimer.singleShot(0,window.start_service)
        def report():
            cameras=all(k in window.frames for k in ('beam','wrist'))
            print('STANDBY',window.status.text(),'dual_preview',cameras,
                  'fresh',window.fresh(),'listening',window.listen.isChecked(),flush=True)
            if window.fresh() or time.monotonic()-started>160:probe.stop()
        started=time.monotonic()
        probe=ui.QTimer(window)
        probe.timeout.connect(report)
        probe.start(2000)
    try:return app.exec_()
    finally:window.release_relay()

def health(key):
    c=http.client.HTTPConnection('127.0.0.1',net.LOCAL_PORT,timeout=5)
    try:
        c.request("GET","/v1/models",headers={"Authorization":"Bearer "+key})
        r=c.getresponse(); data=r.read()
        return r.status==200 and expected_model(data)
    except (OSError,ValueError,http.client.HTTPException):return False
    finally:c.close()

def environment(key):
    work=ROOT/'.isaacsim-local/fast-rua'
    return dict(os.environ,
        FAST_RUA_WORK=str(work),HF_HOME=str(work/'cache/hf'),HF_HUB_OFFLINE='1',
        XDG_CACHE_HOME=str(work/'cache'),PYTHONDONTWRITEBYTECODE='1',
        PYTHONPATH=os.pathsep.join(map(str,[ui.CAMERA_WORK/'sdk',work/'deps',work/'upstream/harness/src',ROOT,FAST])),
        RUA_PORT=str(net.LOCAL_PORT),RUA_MODEL=net.MODEL,VLLM_API_KEY=key,
        RUA_ENDPOINT='http://127.0.0.1:'+str(net.LOCAL_PORT))

def observation_ok(path):
    """Check the terminal report; human verification of the scene is separate."""
    last=None
    with path.open('rb') as lines:
        for line in lines:
            try:record=json.loads(line)
            except (ValueError,UnicodeError):continue
            if not isinstance(record,dict):continue
            if record.get('event')=='error':return False
            if record.get('event')=='decision':last=record.get('text')
    try:
        turn=json.loads(last)
        fn=turn['tool_calls'][-1]['function']
        return fn['name']=='finish' and json.loads(fn['arguments'])['status']=='done'
    except (ValueError,KeyError,IndexError,TypeError):
        return False

def supervised(allow_blue=False):
    import queue
    # One fresh command at a time. Inference never selects a management action.
    stop=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,lambda *_:stop.set())
    session=secrets.token_hex(6)
    commands=queue.Queue()
    last=[time.monotonic()]
    active=[None]
    def cancel():
        p=active[0]
        if p and p.poll() is None:
            if p.stdin and not p.stdin.closed:p.stdin.close()
    def watch():
        for line in sys.stdin:
            cmd=line.strip()
            if cmd=='heartbeat':
                last[0]=time.monotonic()
            elif cmd=='STOP':
                stop.set();break
            elif cmd in ('sim','observe','blue','verify','replay','vision','exit'):
                if not active[0]:commands.put((cmd,time.monotonic()))
        stop.set()
    threading.Thread(target=watch,daemon=True).start()
    with net.frontend() as proxy:
        print('SESSION',session,proxy.dev,proxy.ue,flush=True)
        key=secrets.token_hex(28)
        logpath=HERE/'runs'/('service-'+session+'.log')
        service=subprocess.Popen(['ssh',*management(LABEL)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        def service_log():
            with logpath.open('w') as out:
                for b in service.stdout:
                    line=b.decode('utf8','replace').replace(key,'[private]')
                    out.write(line);out.flush()
        threading.Thread(target=service_log,daemon=True).start()
        def keepalive():
            while not stop.wait(1):
                if time.monotonic()-last[0]>6 or service.poll() is not None:
                    stop.set();break
                try:service.stdin.write(b'heartbeat\n');service.stdin.flush()
                except (BrokenPipeError,ValueError):stop.set();break
            cancel()
        try:
            service.stdin.write((key+'\n').encode()); service.stdin.flush()
            keeper=threading.Thread(target=keepalive,daemon=True);keeper.start()
            until=time.monotonic()+360
            while not stop.wait(2):
                if health(key):break
                if time.monotonic()>until:raise TimeoutError('Model not available, inspect service log')
            if stop.is_set():raise RuntimeError('Service or supervision unavailable')
            print('READY',net.MODEL,flush=True)
            used=False;observed=False;observed_at=0
            while not stop.is_set():
                try:cmd,stamp=commands.get(timeout=.25)
                except queue.Empty:continue
                if cmd=='exit':break
                if time.monotonic()-stamp>4 or not health(key) or stop.is_set():
                    print('DENIED',cmd,'stale or offline',flush=True);continue
                if cmd=='verify':
                    print('VERIFIED',net.MODEL,flush=True);continue
                prompt=None
                if cmd=='sim':
                    argv=['bash','fast_rua_c6/run.sh','blocks','--policy','27b','--dflash-port',str(net.LOCAL_PORT),'--seed','42','--count','1']
                elif cmd=='vision':
                    argv=[ui.PYTHON,'-Bu',str(HERE/'live_vision.py'),'--supervised']
                elif cmd=='replay':
                    argv=[ui.PYTHON,'-Bu',str(HERE/'replay.py')]
                elif cmd=='observe':
                    argv=[ui.PYTHON,'-Bu',str(HERE/'observe.py')]
                    prompt='只观察，不移动机械臂。请测量蓝色方块和灰盒，报告位置、盒内是否空、是否持物，然后用独立的 finish 工具结束。'
                elif cmd=='blue' and allow_blue and observed and not used and time.monotonic()-observed_at<60:
                    used=True
                    argv=[ui.PYTHON,'-Bu',str(FAST/'general_task.py')]
                    prompt=('将蓝色的物块放进盒子里。只操作一个蓝色方块，放到空灰盒中央。'
                            '先确认空爪、目标与空盒并测量，遵循当前方块技能，使用 place_block。'
                            '仅一次抓取尝试，放置后复查并用独立 finish 结束。'
                            '如不确定、不可达、工具报错或接触异常就停止并报告，不得重抓、自动恢复或回家。')
                else:
                    print('DENIED',cmd,flush=True);continue
                tag=f'{cmd}-{session}-{int(time.monotonic())}'
                print('BEGIN',tag,flush=True)
                if stop.is_set():break
                with (HERE/'runs'/(tag+'.log')).open('wb') as out:
                    p=subprocess.Popen(argv,stdin=subprocess.PIPE,stdout=out,stderr=subprocess.STDOUT,env=environment(key))
                    active[0]=p
                    try:
                        if prompt and not stop.is_set():
                            p.stdin.write((prompt+'\n').encode('utf8'));p.stdin.flush()
                        while p.poll() is None:
                            if stop.is_set():cancel()
                            time.sleep(.1)
                    finally:
                        cancel();p.wait()
                        if not p.stdin.closed:p.stdin.close()
                        active[0]=None
                    if cmd=='observe':
                        observed=(p.returncode==0 and observation_ok(HERE/'runs'/(tag+'.log')))
                        observed_at=time.monotonic()
                    print('END',tag,p.returncode,'observation',observed,flush=True)
        finally:
            stop.set();cancel()
            try:service.stdin.write(b'stop\n');service.stdin.flush()
            except (BrokenPipeError,ValueError):pass
            service.stdin.close()
            try:service.wait(20)
            except subprocess.TimeoutExpired:service.terminate();service.wait()
            proxy.shutdown()
            print('CLOSED',session,flush=True)

if __name__=='__main__':
    configure()
    if sys.argv[1:]==['--supervised']:supervised()
    elif sys.argv[1:]==['--supervised','--allow-blue-once']:supervised(True)
    elif sys.argv[1:]==['--standby']:sys.exit(run_gui(standby=True))
    elif not sys.argv[1:]:sys.exit(run_gui())
    else:raise SystemExit('unknown option')
