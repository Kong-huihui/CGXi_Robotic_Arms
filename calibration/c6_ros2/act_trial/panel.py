"""Local ACT operator panel. The detached worker owns the cameras and the C6."""
import json
import subprocess
import sys
import time
from pathlib import Path

from PyQt5.QtCore import QProcess, QTimer, Qt, QUrl
from PyQt5.QtGui import QDesktopServices, QPixmap
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                             QMessageBox, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout, QWidget)
from run import CHECK, LAST, ROOT, SRC, UNIT
from temporal import LIMIT, PROFILE
from parking import STEPS as PARK_STEPS

STYLE = """
QWidget {background:#10161e; color:#e8edf3; font:15px 'Noto Sans CJK SC';}
QLabel {background:transparent;}
QLabel#title {font-size:24px; font-weight:700;}
QLabel#quiet {color:#9eafc1; font-size:13px;}
QLabel#number {font:600 19px 'DejaVu Sans Mono','Noto Sans CJK SC';}
QLabel#cam {background:#090e14; border:1px solid #2c3848; color:#97a8b8;}
QLabel#stamp {color:#f3c686; background:#32291d; padding:5px 11px; border-radius:5px;}
QFrame#data {background:#1a2430; border-radius:10px;}
QProgressBar {background:#293849; border:0; border-radius:4px; max-height:8px;}
QProgressBar::chunk {background:#60dcc0; border-radius:4px;}
QPushButton {border:1px solid #344456; border-radius:7px; padding:10px 14px;
                       background:#1d2937; font-weight:600;}
QPushButton:hover:hover {background:#2a3e52;}
QPushButton#start {background:#61dfbf; color:#102b27; border:1px solid #61dfbf; font-size:17px;}
QPushButton#start:hover {background:#86f0d6;}
QPushButton#park {background:#243f60; border:1px solid #5179a3; color:#dceeff;}
QPushButton#park:hover {background:#32597f;}
QPushButton#stop {background:#ac3345; border:1px solid #e46b78; color:white;}
QPushButton#stop:hover {background:#cc475b;}
QPushButton:disabled,QPushButton#start:disabled,QPushButton#park:disabled,QPushButton#stop:disabled
  {background:#1a232f; border:1px solid #263344; color:#758699;}
QPushButton:pressed,QPushButton#start:pressed {background:#3fac98;}
"""


def read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def latest(path):
    try:
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size-8192))
            for line in reversed(f.readlines()):
                try:
                    return json.loads(line)
                except ValueError:
                    continue
    except OSError:
        pass
    return {}


def valid_job(path):
    return path.parent == CHECK and path.name.startswith("act40.") and path.is_dir() and not path.is_symlink()


def last_job():
    try:
        path = Path(LAST.read_text().strip())
        if valid_job(path):
            return path
    except OSError:
        pass
    return None


def latest_device_job():
    # The offline regression entry point also updates LAST, but has no camera frames.
    candidates = (p for p in CHECK.glob("act40.*/request.json") if valid_job(p.parent)
                  and read(p).get("mode") in ("move", "check", "observe", "park"))
    newest = max(candidates, key=lambda path: path.stat().st_mtime_ns, default=None)
    return newest.parent if newest else None


def label(value="", kind=""):
    item = QLabel(value)
    item.setTextFormat(Qt.PlainText)
    item.setObjectName(kind)
    return item


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(14)
    for item in items:
        if item is None:
            layout.addStretch()
        elif isinstance(item, QVBoxLayout):
            layout.addLayout(item, 1)
        else:
            layout.addWidget(item)
    return layout


def button(name, kind, action):
    item = QPushButton(name)
    item.setObjectName(kind)
    item.setCursor(Qt.PointingHandCursor)
    item.setFocusPolicy(Qt.NoFocus)
    item.clicked.connect(action)
    return item


class Panel(QWidget):
    def __init__(self, monitor=True, resident=False):
        super().__init__()
        self.resident = resident
        self.setWindowTitle("CGxi  ·  ACT 右臂控制台")
        self.setStyleSheet(STYLE)
        self.resize(1080, 636)
        self.job = None
        self.offline_job = self.last_device = None
        self.busy = False
        self.notice = ""
        self.launch = QProcess(self)
        self.launch.setProcessChannelMode(QProcess.MergedChannels)
        self.launch.setWorkingDirectory(str(ROOT))
        self.launch.finished.connect(self.launched)
        self.launch.errorOccurred.connect(self.launch_error)
        self.monitor = QProcess(self)
        self.monitor.finished.connect(self.refresh)
        self.monitor.errorOccurred.connect(self.unavailable)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(14)
        self.stamp = label("正在读取会话", "stamp")
        self.logs = button("运行目录", "", self.open_job)
        layout.addLayout(row(label("ACT   /   右臂控制台", "title"),
                             label("C6   ·   AG-105   /   EPOCH 109", "quiet"),
                             None, self.stamp, self.logs))
        self.views = {}
        self.captions = {}
        cams = []
        for key, desc in (("beam", "01    横梁相机"), ("right_wrist", "02    腕部相机")):
            view = self.views[key] = label("等待会话画面", "cam")
            view.setAlignment(Qt.AlignCenter)
            view.setMinimumSize(320, 182)
            view.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            stamp = self.captions[key] = label("未连接", "quiet")
            cam = QVBoxLayout()
            cam.addLayout(row(label(desc), None, stamp))
            cam.addWidget(view, 1)
            cams.append(cam)
        layout.addLayout(row(*cams), 1)
        card = QFrame()
        card.setObjectName("data")
        metrics = QVBoxLayout(card)
        metrics.setContentsMargins(18, 14, 18, 15)
        self.values = []
        self.headings = []
        cells = []
        for title in ("动作步数 / 上限", "指尖高度 · mm", "夹爪开度 · mm", "夹爪反馈", "本轮耗时"):
            box = QVBoxLayout()
            heading = label(title, "quiet")
            self.headings.append(heading)
            box.addWidget(heading)
            value = label("—","number")
            self.values.append(value)
            box.addWidget(value)
            cells.append(box)
        metrics.addLayout(row(*cells))
        self.bar = QProgressBar()
        self.bar.setRange(0,LIMIT)
        self.bar.setTextVisible(False)
        metrics.addWidget(self.bar)
        layout.addWidget(card)
        self.status = label()
        self.status.setMinimumHeight(42)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.park = button("空爪回位", "park", lambda: self.submit("park"))
        self.park.setToolTip("白纸上方空爪回训练起点。点击后检查、张爪、仿真并执行，结束后等待手动开始。")
        self.check = button("只读检查起点", "", lambda: self.submit("check"))
        self.start = button("▶   真机执行一轮", "start", lambda: self.submit("move"))
        self.stop = button("■   请求停止", "stop", self.request_stop)
        layout.addLayout(row(self.park, self.check, None, self.start, self.stop))
        self.controls(False, False)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        if monitor:
            self.timer.start(400)
            self.poll()

    def poll(self):
        if self.monitor.state() == QProcess.NotRunning:
            self.monitor.start("systemctl", ["--user", "show", UNIT, "--no-pager", "-p",
                                              "ActiveState,InvocationID"])

    def controls(self, idle, running):
        self.busy = running
        for item in (self.start, self.check, self.park):
            item.setEnabled(idle)
        self.stop.setEnabled(running and self.job is not None)
        self.logs.setEnabled(self.job is not None)

    def unavailable(self, *_):
        self.stamp.setText("会话状态未知")
        self.status.setText("无法读取 systemd 会话，请查看运行目录。")
        self.controls(False, self.busy)

    def submit(self, mode):
        if self.busy or not self.start.isEnabled() or self.launch.state() != QProcess.NotRunning:
            return
        self.controls(False, False)
        self.notice = ""
        self.stamp.setText("启动中")
        args = ["-B", str(SRC/"run.py"), mode]
        self.launch.start("/usr/bin/python3", args)

    def launch_error(self, *_):
        self.notice = self.launch.errorString()
        self.poll()

    def launched(self, code, *_):
        output = bytes(self.launch.readAllStandardOutput()).decode(errors="replace")
        if code:
            self.notice = output.strip()[-220:] or "启动失败"
        self.poll()

    def open_job(self):
        if self.job:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.job)))

    def request_stop(self):
        # The worker only reads its own unique request file. Never stop a successor.
        if self.busy and self.job and valid_job(self.job):
            try:
                (self.job/"stop.request").touch()
                self.stamp.setText("已请求停止")
                self.stop.setEnabled(False)
            except OSError as exc:
                self.status.setText(str(exc))

    def refresh(self, code, *_):
        data = bytes(self.monitor.readAllStandardOutput()).decode(errors="replace")
        unit = dict(s.split("=",1) for s in data.splitlines() if "=" in s)
        if code or not unit.get("ActiveState"):
            self.unavailable()
            return
        if self.launch.state() != QProcess.NotRunning:
            return
        active = unit["ActiveState"] not in ("inactive", "failed")
        job = last_job()
        if active and (not job or not unit.get("InvocationID") or
                       read(job/"owner.json").get("invocation") != unit["InvocationID"]):
            self.controls(False, False)
            self.stamp.setText("等待会话信息")
            return
        if not active and job and read(job/"request.json").get("mode") in ("offline","replay","park-offline"):
            if self.offline_job != job:
                self.offline_job = job
                self.last_device = latest_device_job()
            job = self.last_device or job
        self.render(job, active)

    def render(self, job, active):
        self.job = job
        self.controls(not active, active)
        historical = job is not None and not active
        self.headings[0].setText("上次步数 / 上限" if historical else "动作步数 / 上限")
        self.headings[-1].setText("上次耗时" if historical else "本轮耗时")
        mode = read(job/"request.json") if job else {}
        parking = mode.get("mode") in ("park","park-offline")
        name = {"check":"只读检查", "move":"真机单轮", "observe":"只读观测",
                "park":"空爪回位", "park-offline":"离线回位测试",
                "offline":"离线测试", "replay":"录像回放"}.get(mode.get("mode"), "空闲")
        for key, view in self.views.items():
            path = job/(key+".png") if job else None
            try:
                age = time.time()-path.stat().st_mtime if path else None
            except OSError:
                age = None
            pix = QPixmap(str(path)) if age is not None else QPixmap()
            if pix.isNull():
                view.setText("启动会话后显示双路画面")
                caption = "无画面"
            else:
                view.setPixmap(pix.scaled(view.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
                caption = ("实时" if 0 <= age < 1 else "画面未更新") if active else "上一轮末帧"
            self.captions[key].setText(caption)
        end = read(job/"result.json") if job else {}
        event = latest(job/"session.jsonl") if job else {}
        trace = latest(job/"move/trace.jsonl") if job else {}
        step = trace.get("progress", 0)
        # Sessions saved before the variable endpoint used 840, including early previews.
        limit = PARK_STEPS if parking else mode.get("step_limit", 840 if job else LIMIT)
        self.bar.setMaximum(limit)
        self.bar.setValue(step)
        samples = [f"{step} / {limit}" if trace else "—", "—", "—", "—", "—"]
        if trace:
            code = trace["gripper"]["0x0201"]
            samples[1:4] = [f"{trace['tip_mm'][2]:.1f}", f"{trace['width_mm']:.1f}",
                            {0:"运动",1:"到位",2:"夹持",3:"报告滑脱"}.get(code, "未知")]
        if job and (job/"request.json").exists() and (active or end):
            seconds = max(0,int(end.get("finished",time.time())-(job/"request.json").stat().st_mtime))
            samples[-1] = f"{seconds//60:02d}:{seconds%60:02d}"
        for field, value in zip(self.values, samples):
            field.setText(value)
        variant = "ACT 时序集成" if mode.get("profile")==PROFILE else "历史记录"
        prefix = name+"   " if parking else (variant+" · "+name+"   ") if job else ""
        if active:
            phase = {"snapshot":"核对初始关节角与开度", "policy":"加载模型", "test":"反馈自检",
                     "mock":"模拟首段", "check":"只读预测", "move":"执行中",
                     "status":"独立回读停稳状态"}.get(event.get("name"), "准备中")
            if parking:
                phase = {"read":"读取空爪与关节位置", "open":"原地张开空爪", "ready":"确认张爪后姿态",
                         "preview":"模拟张爪", "physics":"规划与 Isaac Sim 验证", "test":"反馈自检",
                         "mock":"模拟回位全程", "check":"复核回位起点", "move":"执行回位",
                         "status":"独立回读停稳状态"}.get(event.get("name"), "准备中")
            if (job/"stop.request").exists():
                phase = "已请求停止，等待进程退出"
                self.stop.setEnabled(False)
            self.stamp.setText(name+"  /  "+phase)
            msg = prefix + phase
            if trace.get("predicted_end") is not None:
                msg += "    预计在第 %d 步结束" % trace["predicted_end"]
        else:
            outcome = end.get("outcome")
            self.stamp.setText("空闲   /   无活动会话")
            msg = {"sequence_complete":"指令序列已完成，请看画面确认落点。",
                   "parked":"已回到训练起点，空爪全开。等待手动启动 ACT。",
                   "already_parked":"已在训练起点，空爪全开，未下发动作。",
                   "park_offline_complete":"回位离线验证通过，未连接真机。",
                   "check_complete":"起点及只读预测通过，执行时会重新检查。",
                   "offline_complete":"离线回放已完成，未连接真机。",
                   "read_only_preview":"只读观测已完成。", "stopped":"会话已停止。",
                   "replay_complete":"录像回放已完成。"}.get(outcome, "可先只读检查起点。")
            if outcome == "sequence_complete" and read(job/"status/state.json"):
                msg = "序列完成，已回读停稳。再次执行前请先回位。"
                if mode.get("profile")==PROFILE or mode.get("continuous"):
                    msg = (f"终止头在第 {step} 步结束。" if trace.get("end_reason") == "learned" else f"达到 {limit} 步上限。") + msg
            if outcome == "error":
                msg = end.get("error","执行异常")
                if "not at the open-jaw training start" in msg:
                    msg = "右臂未在训练起点或夹爪未全开，未执行。请先回位。"
                elif parking and "park-read" in msg and (job/"read.log").is_file():
                    log = (job/"read.log").read_text(errors="replace")
                    if "bwrap:" in log:
                        msg = "读取前隔离环境启动失败，未发出动作。详见 read.log。"
                    else:
                        msg = "初始回读失败，未发出动作。详见 read.log。"
                elif "Command " in msg:
                    msg = "进程异常，请查看运行目录中的 service.log。"
            elif job and not end:
                msg = "上一轮没有结束记录，请核对现场状态。"
            msg = self.notice or (("上次  /  "+prefix if job else "")+msg)
        self.status.setText(msg)

    def present(self):
        if not self.timer.isActive():
            self.controls(False, False)
            self.timer.start(400)
            self.poll()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def keyPressEvent(self, event):
        if (self.resident and event.key() == Qt.Key_Q and event.modifiers() == Qt.ControlModifier
                and not self.busy and self.launch.state() == QProcess.NotRunning):
            self.resident = False
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        if self.busy or self.launch.state() != QProcess.NotRunning:
            self.showMinimized()
            event.ignore()
        elif self.resident:
            self.timer.stop()
            self.hide()
            event.ignore()
        else:
            self.timer.stop()
            if self.monitor.state() != QProcess.NotRunning:
                self.monitor.waitForFinished(500)
            super().closeEvent(event)


def check_sandbox():
    # Test both real-mode and offline namespaces. Never retry a device command.
    for flags in ([], ["--unshare-net"]):
        subprocess.run(["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
                        *flags, "/usr/bin/true"], check=True, capture_output=True, timeout=5)


def main():
    app = QApplication(sys.argv)
    # A desktop relaunch may only show the window. No control messages are accepted.
    address = str(CHECK/"act-panel.sock")
    peer = QLocalSocket()
    peer.connectToServer(address)
    if peer.waitForConnected(500):
        peer.disconnectFromServer()
        return 0
    try:
        check_sandbox()
    except (OSError, subprocess.SubprocessError) as exc:
        detail = (getattr(exc, "stderr", None) or b"").decode(errors="replace").strip()
        QMessageBox.warning(None, "ACT 控制台启动失败",
            "当前启动环境无法运行 bwrap。请从可用的项目会话启动控制台。未连接设备。\n" + (detail or str(exc)))
        return 1
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    if peer.error() == QLocalSocket.ConnectionRefusedError:
        QLocalServer.removeServer(address)
    if not server.listen(address):
        raise RuntimeError(server.errorString())
    panel = Panel(resident="--resident" in sys.argv)

    def wake():
        while server.hasPendingConnections():
            server.nextPendingConnection().deleteLater()
        panel.present()

    server.newConnection.connect(wake)
    app.aboutToQuit.connect(server.close)
    panel.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
