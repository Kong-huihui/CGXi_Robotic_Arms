"""Dual-link Fast-RUA console. The viewer is never on the inference critical path."""
from collections import deque
import argparse,sys,time
from PyQt5.QtWidgets import QComboBox,QWidget,QPushButton,QLabel,QShortcut,QApplication
from PyQt5.QtCore import QTimer,Qt,QProcess
from pathlib import Path
from PyQt5.QtGui import QPainter,QKeySequence
import start as s
from start import ui,net
from demo_bus import Feed
from edge_screen import block,line,text,dot,TEAL,BLUE,MUTED,AMBER,WHITE,size_text,number

NAMES={'5g':'自建 5G','ssh':'Wi-Fi SSH'}
MODEL='PRO 6000 · Fast-RUA 27B'

def management(selection):
    if selection!=MODEL:raise ValueError('unknown inference host')
    args=s.management(s.LABEL)
    if args[-1].count('rua5g/transport.py')!=1:raise RuntimeError('gateway launcher mismatch')
    args[-1]=args[-1].replace('rua5g/transport.py','rua5g/edge_service.py')
    return args

def configure():
    s.configure()
    ui.MODELS[MODEL]=s.PRO
    ui.ssh_command=management

def ssh_args(ip):
    return ['-NT','-S','none','-b',ip,'-oBatchMode=yes','-oStrictHostKeyChecking=yes',
            '-oUpdateHostKeys=no','-oExitOnForwardFailure=yes','-oConnectTimeout=6',
            '-oServerAliveInterval=5','-oServerAliveCountMax=2','-L',
            f'{net.LO}:{net.SSH_LOCAL}:{net.LO}:{net.SSH_EDGE}',ui.RTX.host]

def seconds(ms):
    return '—' if number(ms) is None else f'{ms/1000:.2f} s'

class TimingBar(QWidget):
    """Task clock plus per-request measurements from the existing local feed."""
    def __init__(self):
        super().__init__()
        self.reset()
        self.setToolTip('任务用时从提交到执行进程退出，包含本机感知和机械臂动作。\n'
            '本轮为端侧中继处理一次模型请求的总时间。通信为收发、等待和建连扣除边端模型服务用时的估计值。\n'
            '分项取自同一请求。编解码等本机开销未列入分项，缺少数据时显示 —。')
    def reset(self,at=None):
        self.started=at
        self.ended=None
        self.last={}
        self.seen=set()
        self.update()
    def duration(self,now):
        if self.started is None:return None
        return max(0.,(self.ended if self.ended is not None else now)-self.started)
    def accept(self,e):
        at=number(e.get('at'))
        key=e.get('request')
        if (self.started is None or at is None or at<self.started or
                (self.ended is not None and at>self.ended) or
                e.get('kind') not in ('input','result') or not isinstance(key,str)
                or not key or key in self.seen or at<self.last.get('at',0)):return False
        self.last=e
        self.update()
        if e['kind']=='result':
            self.seen.add(key)
            return True
        return False
    def values(self,now):
        elapsed=self.duration(now)
        e=self.last
        pending=e.get('kind')=='input'
        ok=e.get('status')==200
        full=e.get('elapsed_ms')
        if pending:
            full=max(0.,((self.ended if self.ended is not None else now)-e['at'])*1000)
        return [('任务用时',seconds(elapsed*1000 if elapsed is not None else None),WHITE),
                ('请求中' if pending and self.ended is None else '本轮用时',
                 seconds(full) if not pending or self.ended is None else '—',AMBER if pending else WHITE),
                ('通信估算',seconds(e.get('communication_ms') if ok else None),BLUE),
                ('模型推理',seconds(e.get('backend_ms') if ok else None),TEAL)]
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self.width()/796,self.height()/70)
        block(p,1,1,794,68,'#0b1828')
        for i,(name,val,color) in enumerate(self.values(time.monotonic())):
            if i:line(p,199*i,12,199*i,58,'#29415a')
            text(p,199*i+8,2,183,26,name,15,MUTED,center=True)
            text(p,199*i+8,26,183,40,val,24,color,True,mono=True,center=True)
        p.end()

class Telemetry(QWidget):
    def __init__(self,window):
        super().__init__()
        self.win=window
        self.feed=Feed('ue')
        self.graph=deque(maxlen=48)
        self.sample=0.
        self.reset()
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(100)
    def reset(self):
        self.previous=self.rates=None
        self.current={}
        self.n=0
        self.update()
    def tick(self):
        dirty=False
        w=self.win
        for e in self.feed.drain():
            if e['kind'] not in ('input','result') or not w.relay or e['session']!=w.relay.session:continue
            dirty=True
            if self.current.get('request')!=e.get('request'):self.n+=1
            self.current=e
            if w.timing.accept(e):w.append_timing(e)
        if w.timing.started is not None and w.timing.ended is None:w.timing.update()
        now=time.monotonic()
        if now-self.sample>=.5:
            self.sample=now
            self.rates=None
            if w.relay:
                try:
                    d=Path('/sys/class/net')/w.relay.dev/'statistics'
                    counts=[int((d/name).read_text()) for name in ('tx_bytes','rx_bytes')]
                    if self.previous:
                        stamp,prev=self.previous
                        self.rates=[max(0,(a-b)*8/1e6/(now-stamp)) for a,b in zip(counts,prev)]
                    self.previous=now,counts
                except (ValueError,OSError):self.previous=None
            v=self.feed.gpu()
            self.graph.append(v[0] if v else None)
            dirty=True
        if dirty:self.update()
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self.width()/1600,self.height()/126)
        block(p,1,1,1598,124)
        cur=self.current
        pending=cur.get('kind')=='input'
        gpu=self.feed.gpu()
        value=lambda k:cur.get(k)
        rid=cur.get('request','')[-6:].upper()
        if pending:extra='请求进行中'
        elif rid and value('status')!=200:extra='请求未成功'
        elif rid:extra=f'第 {self.n} 次请求   ·   已回复'
        else:extra='等待推理请求'
        speed=lambda i:f'网口 {"↑↓"[i]} {self.rates[i]:.2f} Mbps' if self.rates else '等待网口采样'
        labels=[('请求编号',rid or '—',extra,TEAL if self.win.mode=='5g' else BLUE),
            ('上行正文',size_text(value('wire_up')),speed(0),TEAL),
            ('下行正文','···' if pending else size_text(value('down')),speed(1),BLUE),
            ('GPU 利用率',f'{gpu[0]}%' if gpu else '—','',TEAL),
            ('显存占用',f'{gpu[1]/1024:.1f} GiB' if gpu else '—',
             f'共 {gpu[2]/1024:.1f} GiB' if gpu else '等待采样',BLUE)]
        width=1600/len(labels)
        for i,(a,b,c,ink) in enumerate(labels):
            x=width*i
            if i:line(p,x,19,x,107)
            text(p,x+26,7,width-52,32,a,19,MUTED)
            text(p,x+26,37,width-52,46,b,31,ink,True,mono=True)
            text(p,x+26,83,width-52,31,c,17,MUTED)
        gpu_l,gpu_r=3*width+26,4*width-26
        line(p,gpu_l,107,gpu_r,107,'#2a4058')
        prev=None
        for i,g in enumerate(reversed(self.graph)):
            point=(gpu_r-i*(gpu_r-gpu_l)/(self.graph.maxlen-1),107-g*.24) if g is not None else None
            if prev and point:line(p,*prev,*point,TEAL,2)
            if point and not i:dot(p,*point,3,TEAL)
            prev=point
        p.end()

class Demo(s.FiveGConsole):
    def start_task(self,prompt):
        self.submitted_at=time.monotonic()
        super().start_task(prompt)
    def append_timing(self,e):
        # The feed is asynchronous. A separate entry, keyed by request ID,
        # cannot attach a prior result to the next model turn.
        rid=''.join(c for c in e['request'][-6:].upper() if c in '0123456789ABCDEF')
        path='5G' if e.get('mode')=='5g' else 'Wi-Fi SSH'
        elapsed=seconds(e.get('elapsed_ms'))
        if e.get('status')==200:
            info=(f"本轮 {elapsed}　通信估算 {seconds(e.get('communication_ms'))}　"
                  f"模型推理 {seconds(e.get('backend_ms'))}")
        else:info=f"本轮 {elapsed}　请求未成功"
        self.chat.append(f'<p style="color:#86c8ff;margin-top:7px">{path} · {rid}　{info}</p>')
        self.chat.verticalScrollBar().setValue(self.chat.verticalScrollBar().maximum())
    def append(self,speaker,text,detail=''):
        if speaker=='你' and detail=='真机执行' and hasattr(self,'timing'):
            self.timing.reset(getattr(self,'submitted_at',time.monotonic()))
        if speaker.startswith('Fast-RUA ') and detail:
            detail='本轮响应 '+detail
        super().append(speaker,text,detail)
    def task_finished(self,*status):
        active=self.in_task
        super().task_finished(*status)
        if active and not self.in_task and self.timing.started is not None:
            self.timing.ended=time.monotonic()
            self.timing.update()
            self.append('任务计时',f'本次任务用时 {self.timing.duration(self.timing.ended):.2f} 秒')
    def clear_history(self):
        if self.task.state()==QProcess.NotRunning and not self.in_task:
            super().clear_history()
            self.timing.reset()
    def build(self):
        self.mode='5g'
        self.tunnel=None
        self.changing=False
        self.seen_online=False
        self.link_notice=''
        self.launch_time=0.
        self.scale_group=None
        super().build()
        self.setMinimumSize(1100,690)
        self.resize(1520,915)
        self.setWindowTitle('网联具身智能  /  端侧控制   ·   CGxi C6   ·   Fast-RUA 27B')
        layout=self.layout()
        header=layout.itemAt(0).layout()
        heading=header.itemAt(0).layout()
        title=heading.itemAt(0).widget()
        title.setTextFormat(Qt.RichText)
        title.setText('网联具身智能　<font color="#91a9c1">/</font>　<font color="#61e4c4">端侧控制</font>')
        for widget in self.findChildren(QLabel):
            names={'横梁相机':'CAM 01    /    横梁相机','腕部相机':'CAM 02    /    腕部相机','真机执行':'任务与推理记录'}
            if widget.text() in names:
                widget.setText(names[widget.text()])
                widget.setStyleSheet('color:#a1e8dc;font-weight:bold;')
        heading.itemAt(1).widget().setText('CGxi C6     ·     RTX 5060 Ti     →     PRO 6000    /    Fast-RUA 27B')
        self.model_choice.setCurrentText(MODEL)
        self.model_choice.hide()
        self.path=QComboBox()
        for key,name in NAMES.items():self.path.addItem(name,key)
        self.path.setObjectName('path')
        self.path.setToolTip('推理空闲时可以切换。免按键模式请保持静音，等待任务完成。')
        self.path.currentIndexChanged.connect(self.change_mode)
        header.insertWidget(1,ui.label('通信','muted'))
        header.insertWidget(2,self.path)
        self.retry=QPushButton('重连')
        self.retry.hide()
        self.retry.setToolTip('只重新连接所选数据链路，不重新加载模型或提交任务。')
        self.retry.clicked.connect(self.reconnect)
        header.insertWidget(3,self.retry)
        self.timing=TimingBar()
        right=self.chat.parentWidget().layout()
        right.insertWidget(right.indexOf(self.chat),self.timing)
        self.telemetry=Telemetry(self)
        layout.insertWidget(1,self.telemetry)
        self.cancel.setObjectName('stop')
        self.latency.setMaximumWidth(335)
        self.latency.setWordWrap(True)
        self.full=QShortcut(QKeySequence('F11'),self)
        self.full.activated.connect(lambda:self.showNormal() if self.isFullScreen() else self.showFullScreen())
        self._refresh_size()
    def _refresh_size(self):
        if not hasattr(self,'telemetry'):return
        k=min(self.width()/1600,self.height()/900)
        if self.scale_group==round(k,2):return
        self.scale_group=round(k,2)
        f=max(13,int(k*17))
        self.telemetry.setFixedHeight(max(84,int(126*k)))
        self.timing.setFixedHeight(max(54,int(70*k)))
        self.input.setFixedHeight(max(55,int(k*78)))
        self.note.setMinimumHeight(int(44*k))
        self.latency.setMaximumWidth(int(374*k))
        self.layout().setContentsMargins(*([max(9,int(k*19))]*4))
        self.layout().setSpacing(max(6,int(12*k)))
        self.setStyleSheet(ui.STYLE+"""
        QWidget {background:#0a121d; color:#f1f6fb;font-size:%dpx;}
        QFrame#panel{background:#121f30;border:1px solid #26394d;border-radius:12px}
        QLabel,QCheckBox{background:transparent}
        QLabel#title{font-size:%dpx;font-weight:700}
        QLabel#status{font-size:%dpx;color:#61e4c4}
        QLabel#muted{font-size:%dpx;color:#a0b5cc}
        QLabel#camera{background:#080f19;border:0}
        QComboBox,QPushButton{padding:%dpx %dpx;border-color:#35516b;background:#1d3045}
        QComboBox#path{background:#133733;color:#7ff0d5;border-color:#3c8178;font-weight:600}
        QPushButton#stop:enabled{background:#85283b;color:white;border-color:#fe8088}
        QPushButton#primary:enabled{background:#61e4c4;color:#082524}
        QPushButton:disabled,QComboBox:disabled{color:#7d8da1;background:#172332}
        QPushButton:hover{border-color:#61e4c4}
        QTextBrowser,QPlainTextEdit {font-size:%dpx;padding:%dpx;background:#0b1521;}
        """%(f,int(k*28),f,max(12,int(k*15)),int(k*7),int(k*12),f+1,int(k*11)))
        self.hint(self.note.text())
    def resizeEvent(self,e):
        super().resizeEvent(e)
        self._refresh_size()
    def hint(self,message,warn=False):
        self.note.setStyleSheet('color:'+('#ffc078' if warn else TEAL)+f';font-size:{max(13,int(self.height()/900*16))}px')
        self.note.setText(message)
    def _idle(self):
        voice_idle = (not self.listen.isChecked() and not self.resume_until) or (
             self.listen.isChecked() and self.handsfree.isChecked() and
             not self.input.toPlainText().strip() and not self.safety_hold and
             ((self.worker is None and self.resume_until) or
              (self.worker is not None and self.muted_at is not None)))
        return (not self.in_task and not self.pending and bool(voice_idle)
             and not self.exiting and not self.stopping_service
             and self.voice.state()==QProcess.NotRunning and self.task.state()==QProcess.NotRunning)
    def memory_status(self,prefix):
        return super().memory_status(prefix) if prefix!='加载中' else self.link_notice or '27B 加载中…'
    def link_status(self,notice=''):
        self.link_notice=notice
        self.retry.setVisible(bool(notice and self.service.state()==QProcess.Running))
        self.status.setStyleSheet('color:#ffc078' if notice else '')
        if notice:self.status.setText(notice)
    def reconnect(self):
        if (self._idle() and not self.changing and self.link_notice and not self.ready
                and self.service.state()==QProcess.Running and self.key):
            self.change_mode()
    def tick(self):
        super().tick()
        if not hasattr(self,'path'):return
        self.path.setEnabled(self._idle() and not self.changing)
        self.retry.setEnabled(self._idle() and not self.changing)
    def can_send(self):
        return not self.changing and super().can_send() and self.fresh()
    def close_tunnel(self):
        t,self.tunnel=self.tunnel,None
        if t:
            t.blockSignals(True)
            if t.state()!=QProcess.NotRunning:
                t.terminate()
                if not t.waitForFinished(1200):t.kill();t.waitForFinished(500)
            t.deleteLater()
    def release_relay(self):
        self.ready=False
        self.health_at=0.
        self.send.setEnabled(False)
        if self.health_reply:
            self.health_reply.abort()
        super().release_relay()
        self.close_tunnel()
        self.telemetry.reset()
    def tunnel_gone(self,t):
        if self.tunnel is not t:return
        self.release_relay()
        self.link_status('SSH 转发中断')
        if self.handsfree.isChecked():self.fault('SSH 中断，等待重连。')
        self.append('通信','Wi-Fi SSH 连接已关闭。检查网络后选择链路重新连接。')
    def connect_link(self):
        self.release_relay()
        self.link_status()
        try:
            self.relay=net.frontend(mode=self.mode,monitor=True)
            if self.mode=='ssh':
                self.tunnel=t=QProcess(self)
                t.setProcessChannelMode(QProcess.MergedChannels)
                t.finished.connect(lambda *_:self.tunnel_gone(t))
                t.start('ssh',ssh_args(self.relay.ue))
                if not t.waitForStarted(1600):raise RuntimeError('Wi-Fi SSH 未启动')
            self.status.setText('正在验证链路')
            return True
        except Exception as e:
            self.release_relay()
            self.link_status('链路不可用')
            self.append('通信',NAMES[self.mode]+' 连接失败。'+
                ('检查基站、模组注册、专用路由和端口。' if self.mode=='5g' else '检查 Wi-Fi 默认路由和 SSH。')+'  '+str(e)[:110])
            return False
    def change_mode(self):
        if not self._idle() or self.changing:
            self.path.blockSignals(True);self.path.setCurrentIndex(self.path.findData(self.mode));self.path.blockSignals(False)
            return
        self.changing=True
        if self.handsfree.isChecked():
            self.fault('正在切换通信链路，当前语句已清除。')
        self.mode=self.path.currentData()
        self.ready=False
        self.health_at=0.
        self.send.setEnabled(False)
        self.telemetry.reset()
        if self.service.state()==QProcess.Running and self.key:
            if self.connect_link():
                self.append('通信','已选择 '+NAMES[self.mode]+'，正在验证模型。')
        else:self.status.setText('推理服务未启动')
        self.changing=False
    def start_service(self):
        if self.service.state()!=QProcess.NotRunning or self.in_task:return
        self.stopping_service=False
        self.seen_online=False
        self.launch_time=time.monotonic()
        if self.connect_link():ui.Console.start_service(self)
    def check_health(self):
        if self.changing or not self.relay or self.health_reply:return
        if self.mode=='ssh' and (not self.tunnel or self.tunnel.state()!=QProcess.Running):return
        super().check_health()
        if self.health_reply is not None:self.health_reply.link_session=self.relay.session
    def health_done(self):
        r=self.health_reply
        if r is None:return
        if (not self.relay or getattr(r,'link_session',None)!=self.relay.session or self.changing
                or self.exiting or self.stopping_service or self.in_task
                or r.rua_session!=self.key or r.rua_round!=self.rounds
                or self.service.state()!=QProcess.Running):
            self.health_reply=None
            r.deleteLater()
            return
        stage=bytes(r.rawHeader(b'X-RUA-Probe'))
        super().health_done()
        if self.ready:
            self.seen_online=True
            if self.link_notice:self.link_status()
            self.status.setText('27B 在线')
            return
        # A switch deliberately clears ready. Its very first failure must
        # replace the pending status even if this link has never succeeded.
        elapsed=time.monotonic()-self.launch_time
        if not self.seen_online and (elapsed<8 or (stage==b'edge' and elapsed<180)):
            if self.link_notice:self.link_status()
            self.status.setText('27B 加载中…')
            return
        if stage==b'edge':notice='模型未就绪 · 重试中'
        else:
            name='5G' if self.mode=='5g' else 'SSH'
            notice=name+(' 连接超时' if stage==b'timeout' else ' 连接失败')+' · 重试中'
        if self.link_notice!=notice:self.link_status(notice)
    def service_finished(self,*args):
        super().service_finished(*args)
        self.link_status()
        self.stopping_service=False
    def closeEvent(self,e):
        super().closeEvent(e)
        if e.isAccepted():
            self.telemetry.timer.stop()
            self.telemetry.feed.close()

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--link',choices=NAMES,default='5g')
    ap.add_argument('--standby',action='store_true')
    ap.add_argument('--windowed',action='store_true')
    args=ap.parse_args()
    configure()
    app=QApplication([sys.argv[0]])
    w=Demo()
    w.path.setCurrentIndex(w.path.findData(args.link))
    if args.windowed:w.show()
    else:w.showFullScreen()
    if args.standby:QTimer.singleShot(0,w.start_service)
    try:return app.exec_()
    finally:w.release_relay()
if __name__=='__main__':sys.exit(main())
