"""Qt process owner for the PICO panel. No ROS, cabinet SDK or motion API."""
from collections import deque
import json
import os
from pathlib import Path
import time

from PyQt5.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, pyqtSignal

from pico_settings import Settings

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / ".isaacsim-local/pico-c6"
MODES = {"follow": "真机跟随", "shadow": "只读联调", "timed-demo": "离线演示", "sim":"Isaac Sim"}


def sim_row(row):
    """Map PhysX feedback to display fields without fabricating cabinet data."""
    p = row["pico"]
    fb = row["feedback"][0]
    return dict(started=row["physics_step"]/240, mode=p["modes"][0],
                kind=None, index=row["tick"], input=p.get("frame"), tracking=p.get("tracking"),
                arm_sent=None, arm_ack_ms=None, cabinet=None, held=False,
                actual_mm=fb["gap_mm"], pads=p.get("toy", {}).get("pads", 0))


class Trace:
    """Consume complete trace records only. The GUI never blocks the stream."""
    def __init__(self):
        self.offset = 0
        self.rows = deque(maxlen=240)
        self.sent = deque(maxlen=40)
        self.count = 0
        self.received = 0.

    def read(self, path, sim=False):
        if not path.is_file():
            return
        with path.open("rb") as stream:
            stream.seek(self.offset)
            for line in stream:
                if not line.endswith(b"\n"):
                    break
                row = json.loads(line)
                if sim:
                    row = sim_row(row)
                elif row.get("replay_time") is not None:
                    row["started"] = row["replay_time"]
                self.offset += len(line)
                self.received = time.monotonic()
                self.rows.append(row)
                if row["kind"] in ("start", "stop") or row["mode"] != "FOLLOW":
                    self.sent.clear()
                if row["arm_sent"] is not None:
                    self.sent.append(row["arm_sent"])
                    self.count += 1
                yield row

    def hz(self, period=.05):
        if len(self.sent) < 2 or self.rows[-1]["started"] - self.sent[-1] > max(.5, 1.5*period):
            return None
        return (len(self.sent)-1) / (self.sent[-1]-self.sent[0])


class Child(QProcess):
    line = pyqtSignal(str)
    done = pyqtSignal(bool)

    def __init__(self, parent):
        super().__init__(parent)
        self.setWorkingDirectory(str(ROOT))
        self.setProcessChannelMode(QProcess.MergedChannels)
        self.readyReadStandardOutput.connect(self.drain)
        self.finished.connect(self.complete)
        self.errorOccurred.connect(self.error_event)

    def launch(self, args, receiver=None):
        self.partial = b""
        self.error_text = ""
        env = QProcessEnvironment.systemEnvironment()
        env.remove("PICO_C6_RECEIVER")
        env.insert("PICO_C6_PANEL_PID", str(os.getpid()))
        if receiver:
            env.insert("PICO_C6_RECEIVER", str(receiver))
        self.setProcessEnvironment(env)
        self.start("/bin/bash", [str(HERE/"pico.sh"), *args])

    def error_event(self, error):
        if error == QProcess.FailedToStart:
            self.error_text = self.errorString()
            self.done.emit(False)

    def drain(self):
        data = self.partial + bytes(self.readAllStandardOutput())
        *lines, self.partial = data.split(b"\n")
        for line in lines:
            s = line.decode("utf-8", "replace").strip()
            if not s or s.startswith("PICO_FRAME"):
                continue
            if ("BLOCK" in s or "Error" in s or s.startswith("Traceback") or
                    (not self.error_text and "PICO_" not in s)):
                self.error_text = s
            self.line.emit(s)

    def complete(self, code, status):
        self.drain()
        self.done.emit(status == QProcess.NormalExit and code == 0)


class Runtime(QObject):
    message = pyqtSignal(str)
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.service, self.job = Child(self), Child(self)
        self.service.line.connect(self.service_line)
        self.job.line.connect(self.job_line)
        self.service.done.connect(self.service_done)
        self.job.done.connect(self.job_done)
        self.receiver = self.folder = None
        self.root_folder = None
        self.rmpflow = True
        self.mode = self.last_mode = None
        self.ready = self.pending = self.closing = self.stopping = False
        self.service_stopping = False
        self.trace = Trace()
        self.stage = "未启动"
        self.problem = ""
        self.settings_file = DATA / "panel-settings.json"
        self.settings_error = ""
        try:
            self.settings = Settings.load(self.settings_file)
        except (OSError, ValueError) as exc:
            self.settings = Settings()
            self.settings_error = f"参数文件读取失败，已显示默认值。{exc}"
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)

    def save_settings(self, settings):
        if self.mode or self.closing:
            raise RuntimeError("请先结束会话再修改参数")
        settings.save(self.settings_file)
        self.settings = settings
        self.settings_error = ""
        self.message.emit(f"已保存   平移 {settings.translation}%   转腕 {settings.rotation}%   "
                          f"规划 {settings.hz} Hz，下次启动生效")
        self.changed.emit()

    def service_line(self, line):
        if line.startswith("PICO_C6_RECEIVER="):
            path = Path(line.partition("=")[2])
            if path.parent == DATA and path.name.startswith("listen."):
                self.receiver = path

    def job_line(self, line):
        if line.startswith("PICO_C6_OUTPUT "):
            path = Path(line.partition(" ")[2])
            if path.parent == (self.receiver if self.mode != "timed-demo" else DATA):
                self.folder = path
                self.root_folder = path
                self.write_stop()
        elif self.mode == "sim" and line.startswith("PICO_MANUAL_RESET "):
            path = Path(line.split(" ", 2)[2])
            if path.parent == self.root_folder:
                self.trace = Trace()
                self.problem = ""
                self.folder = path
                self.stage = "重置仿真"
        elif self.mode == "sim" and line.startswith("G6_BLOCKED"):
            self.problem = line
            self.message.emit(line)
        elif self.mode == "sim" and line.startswith(("PICO_INPUT_HOLD", "PICO_INPUT_READY")):
            self.message.emit(line)
        elif line.startswith("WAIT_PICO"):
            self.stage = "等待手柄"
        elif line.startswith("PICO_C6 "):
            self.stage = "正在同步"
        elif "WAIT_HEAD" in line:
            self.message.emit("未收到头显朝向，请开启 Head，松开侧键再握住。")
        elif "PICO_C6_BLOCKED" in line or "Blocked:" in line:
            self.problem = line

    def toggle_service(self):
        if self.mode or self.service_stopping:
            return
        if self.service.state() != QProcess.NotRunning:
            self.service_stopping = True
            self.service.terminate()
        elif not self.closing:
            self.receiver = None
            self.ready = False
            self.problem = ""
            self.message.emit("正在启动 PC Service")
            self.service.launch(["listen"])
        self.changed.emit()

    def service_done(self, ok):
        unexpected = not self.service_stopping
        self.ready = self.service_stopping = False
        self.receiver = None
        if unexpected:
            self.problem = "PC Service 已退出  " + self.service.error_text
            self.message.emit(self.problem)
            self.stop()
        else:
            self.message.emit("PC Service 已关闭")
        self.changed.emit()

    def start(self, mode, grasp=True, *, rmpflow=True):
        if self.mode or self.closing or self.service_stopping or mode not in MODES:
            return
        self.problem = ""
        if mode != "timed-demo" and self.service.state() == QProcess.NotRunning:
            self.toggle_service()
        self.mode = self.last_mode = mode
        self.rmpflow = rmpflow or mode == "sim"
        self.grasp = grasp and mode in ("follow", "shadow")
        self.trace = Trace()
        self.folder = self.root_folder = None
        self.pending = True
        self.stage = "启动服务"
        self.message.emit(MODES[mode] + (" · RMPflow · 20 Hz" if self.rmpflow else " · 雅可比逆解")
                          + (" · 扳机控制" if mode in ("sim","timed-demo")
                             else " · 允许抓取" if self.grasp else ""))
        self.poll()

    def stop(self):
        if not self.mode or self.stopping:
            return
        if self.pending:
            self.pending = False
            self.mode = None
            self.stage = "已取消"
            self.message.emit("已取消启动")
        else:
            self.stopping = True
            self.stop_time = time.monotonic()
            self.message.emit("正在请求结束会话，等待控制程序返回")
            self.write_stop()
        self.changed.emit()

    def write_stop(self):
        if self.stopping and self.folder:
            try:
                (self.root_folder/"stop.request").touch(exist_ok=True)
            except OSError as exc:
                self.problem = f"停止请求写入失败，请松开侧键并核实现场急停。{exc}"
                self.message.emit(self.problem)

    def job_done(self, ok):
        self.consume()
        if not ok:
            self.problem = self.problem or self.job.error_text or "控制程序异常退出"
            self.message.emit(self.problem)
        self.stage = "会话异常" if self.problem else "会话已结束"
        self.message.emit(f"{MODES[self.mode]}已退出" + (f"，本轮发送 {self.trace.count} 个手臂点"
                          if self.mode == "follow" else ""))
        self.mode = None
        self.stopping = self.pending = False
        if self.closing:
            self.shutdown()
        self.changed.emit()

    def shutdown(self):
        self.closing = True
        self.stop()
        if not self.mode and self.service.state() != QProcess.NotRunning:
            self.toggle_service()

    def consume(self):
        if not self.folder:
            return
        try:
            sim = self.mode == "sim"
            path = self.folder/"trace.jsonl"
            if sim:
                path = next(self.folder.glob("?"*32+".jsonl"), None)
                if path is None:
                    return
            for row in self.trace.read(path, sim):
                kind = row["kind"]
                if kind in ("start", "stop", "jaw"):
                    event = {"start": "接管", "stop": "松开侧键", "jaw": "夹爪目标更新"}[kind]
                    self.message.emit(f"{MODES[self.mode]} · {event}   #{row['index']}")
                if (row.get("gripper", {}).get("0x0201") != 3 and len(self.trace.rows) > 1
                        and row["held"] != self.trace.rows[-2]["held"]):
                    self.message.emit("已检测到夹持" if row["held"] else "已解除夹持")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.problem = "反馈记录读取失败  " + str(exc)
            if self.job.state() != QProcess.NotRunning and not self.stopping:
                self.message.emit(self.problem)
                self.stop()

    def poll(self):
        if self.receiver and not self.ready and not self.service_stopping:
            if (self.receiver/"receiver.ready").exists():
                self.ready = True
                self.message.emit("PC Service 就绪，请在头显开启 Head、Controller 和 Send")
        if self.pending and (self.mode == "timed-demo" or self.ready):
            self.pending = False
            self.stage = "启动中"
            receiver = None if self.mode == "timed-demo" else self.receiver
            args = [self.mode] + (["--grasp"] if self.grasp else [])
            if self.mode != "sim":
                args += self.settings.arguments()
                if self.rmpflow:
                    args[args.index("--hz")+1] = "20"
                    args.append("--rmpflow")
            self.job.launch(args, receiver)
        if self.mode and self.folder:
            if self.stage == "等待手柄" and (self.folder/"buttons.jsonl").exists():
                self.stage = "连接控制柜"
            self.consume()
        self.changed.emit()
