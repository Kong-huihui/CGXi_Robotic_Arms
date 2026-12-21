"""Fast-RUA interactive local inference console."""
import html
import json
import os
import re
from pathlib import Path
import secrets
import sys
import time

from PyQt5.QtCore import QByteArray, QProcess, QProcessEnvironment, QTimer, Qt, QUrl
from PyQt5.QtGui import QPixmap
from PyQt5.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel,
                             QPlainTextEdit, QPushButton, QSizePolicy, QTextBrowser, QVBoxLayout, QWidget)

from inference_hosts import H100, RTX

ROOT = Path(__file__).resolve().parents[1]
CAMERA_WORK = ROOT / ".isaacsim-local/camera-check"
PYTHON = "/home/workcell/miniconda3/envs/myenv/bin/python"
PORT = 18727
RL27 = ("fast-rua-qwen27b-dflash", "serve_vllm_27b.sh", "rua/model/model-00001-of-00002.safetensors")
MODELS = {
    "RTX PRO 6000 · 27B-RL": (*RL27, RTX),
    "H100 · 27B-RL": (*RL27, H100),
    "H100 · 9B-SFT · DFlash": ("fast-rua-qwen9b", "serve_vllm_9b_dflash.sh", "rua/model9b/model.safetensors", H100),
    "H100 · 9B-SFT · 普通": ("fast-rua-qwen9b", "serve_vllm_9b.sh", "rua/model9b/model.safetensors", H100),
}
MODEL = RL27[0]

# The SSH input channel owns the remote subprocess. Closing it releases
# only the process group created by this console.
REMOTE = r'''
set -eu
cd SERVER_ROOT
umask 077
exec 9>rua/accelerate/console.lock
flock -n 9 || { echo CONSOLE_BUSY; exit 1; }
read -r VLLM_API_KEY
export VLLM_API_KEY
if [ ! -f MODEL_FILE ]; then
    if [ -f MODEL_FILE.partial ]; then
        total=$(stat -c %s MODEL_FILE.partial)
        directory=$(dirname MODEL_FILE)
        filename=$(basename MODEL_FILE)
        count=$(find "$directory" -maxdepth 1 -name ".$filename.*" | wc -l)
        complete=$((count*67108864))
        if [ "$complete" -gt "$total" ]; then complete=$total; fi
        printf 'MODEL_DOWNLOAD %s %s\n' "$complete" "$total"
    fi
    echo MODEL_NOT_READY
    exit 1
fi
if [ "LAUNCH_SCRIPT" = "serve_vllm_27b.sh" ]; then
    for file in rua/model/model-00002-of-00002.safetensors rua/model/config.json \
                rua/model/model.safetensors.index.json rua/accelerate/draft/model.safetensors; do
        test -s "$file" || { echo MODEL_NOT_READY; exit 1; }
    done
fi
test -x rua/accelerate/runtime/bin/python && test -s rua/accelerate/LAUNCH_SCRIPT || {
    echo RUNTIME_NOT_READY; exit 1;
}
# Match the GPU memory reservation used by this specific server.
# Inspect the launcher, without sourcing it or changing its configuration.
util=$(awk '{for(i=1;i<=NF;i++) if($i ~ /^GPU_MEM_UTIL=/){split($i,a,"="); print a[2]; exit}}' rua/accelerate/LAUNCH_SCRIPT)
memory=$(nvidia-smi --id=GPU_INDEX --query-gpu=memory.free,memory.total --format=csv,noheader,nounits) || {
    echo GPU_QUERY_FAILED; exit 1;
}
decision=$(awk -F, -v util="$util" '
    NF==2 && util ~ /^0\.[0-9]+$/ && util>0 && util<1 &&
    $1 ~ /^[[:space:]]*[0-9]+[[:space:]]*$/ &&
    $2 ~ /^[[:space:]]*[0-9]+[[:space:]]*$/ {
        free=$1+0; total=$2+0; required=int(total*util)
        if(required<total*util) required++
        printf "GPU_MEMORY %d %d %d", free, required, total
        if(free<required) printf "\nGPU_INSUFFICIENT"
        found=1
    }
    END {if(!found) exit 1}
' <<< "$memory") || { echo GPU_QUERY_FAILED; exit 1; }
printf '%s\n' "$decision"
case "$decision" in *GPU_INSUFFICIENT*) exit 1;; esac
child=
cleanup() {
    [ -n "$child" ] || return 0
    trap '' HUP INT TERM
    kill -TERM -- "-$child" 2>/dev/null || kill -TERM "$child" 2>/dev/null || true
    deadline=$((SECONDS+8))
    while kill -0 -- "-$child" 2>/dev/null && [ "$SECONDS" -lt "$deadline" ]; do
        sleep 0.2
    done
    kill -KILL -- "-$child" 2>/dev/null || true
    wait "$child" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 0' HUP INT TERM
setsid ./server.sh bash rua/accelerate/LAUNCH_SCRIPT &
child=$!
last_heartbeat=$SECONDS
while kill -0 "$child" 2>/dev/null; do
    if read -r -t 1 command; then
        case "$command" in
            stop) break ;;
            heartbeat) last_heartbeat=$SECONDS ;;
        esac
    else
        code=$?
        [ "$code" -gt 128 ] || break
    fi
    if [ "$((SECONDS-last_heartbeat))" -ge 20 ]; then
        echo CONSOLE_HEARTBEAT_EXPIRED
        break
    fi
done
'''

TOOLS = [{"type": "function", "function": {
    "name": "propose_actions",
    "description": "Provide an ordered robot action plan for display and discussion. The tool does not execute motions.",
    "parameters": {"type": "object", "properties": {
        "goal": {"type": "string"},
        "steps": {"type": "array", "items": {"type": "string"}},
        "uncertainty": {"type": "string"},
    }, "required": ["goal", "steps"]}}}]

TEST_PROMPTS = [
    ("观察当前场景", "只观察，不移动机械臂。识别桌面上的黄色方块、蓝色方块和灰盒，测量它们的位置与尺寸，告诉我识别结果。"),
    ("黄块入盒", "把桌面上的黄色方块放到灰盒里面的中央，完成后张开夹爪并退开。"),
    ("蓝块入盒", "把桌面上的蓝色方块放到灰盒里面的中央，完成后张开夹爪并退开。"),
    ("盒内黄下蓝上", "将黄色方块放入灰盒，再将蓝色方块叠在黄色方块正上方，尽量使两个方块中心对齐。"),
    ("盒内蓝下黄上", "将蓝色方块放入灰盒，再将黄色方块叠在蓝色方块正上方，尽量使两个方块中心对齐。"),
    ("桌面并排", "把黄色方块移动到蓝色方块旁边，使两个方块在桌面并排，边缘相隔约5厘米。"),
    ("桌面堆叠", "保持黄色方块当前位置，将蓝色方块叠到黄色方块上，尽量对齐。"),
    ("交换两块位置", "交换黄色方块和蓝色方块在桌面上的位置，最终各自放在对方起初的位置，可利用空桌面暂存。"),
    ("取出上层方块", "如果灰盒内已有堆叠，取出最上面的方块，放置在灰盒旁边的空桌面上；保持下层方块原位。"),
    ("重新对齐堆叠", "如果两个方块已经堆叠，观察当前错位情况，调整最上面的方块，使它与下方方块尽可能对齐。"),
]


STYLE = """
QWidget {background:#101720;color:#e6edf4;font:14px 'Noto Sans CJK SC';}
QLabel {background:transparent;}
QLabel#title {font-size:25px;font-weight:700;}
QLabel#muted {color:#9baec1;font-size:12px;}
QLabel#status {color:#83dac2;font-weight:600;}
QLabel#camera {background:#080e16;border:1px solid #2a3b4e;border-radius:6px;color:#8ca0b4;}
QFrame#panel {background:#171f2b;border:1px solid #2a394b;border-radius:9px;}
QPushButton,QComboBox {background:#243344;border:1px solid #405267;border-radius:6px;padding:8px 12px;}
QPushButton:hover {background:#344a61;}
QPushButton#primary {background:#65dfc0;color:#102e27;font-weight:700;}
QPushButton:disabled,QPushButton#primary:disabled {background:#1d2631;color:#617589;}
QTextBrowser,QPlainTextEdit {background:#0c131c;border:1px solid #2b3a4c;border-radius:7px;padding:9px;selection-background-color:#416b80;}
QCheckBox {spacing:6px;}
"""


def label(text, style=""):
    item = QLabel(text)
    item.setObjectName(style)
    item.setTextFormat(Qt.PlainText)
    return item


def remote_command(selection):
    _, script, checkpoint, server = MODELS[selection]
    return (REMOTE.replace("LAUNCH_SCRIPT", script).replace("MODEL_FILE", checkpoint)
            .replace("SERVER_ROOT", server.root).replace("GPU_INDEX", str(server.gpu)))


def ssh_command(selection, port=PORT):
    server = MODELS[selection][-1]
    return ["-T", "-oBatchMode=yes", "-oExitOnForwardFailure=yes",
            "-oServerAliveInterval=15", "-oServerAliveCountMax=3",
            "-oUpdateHostKeys=no", "-L", f"127.0.0.1:{port}:127.0.0.1:{PORT}",
            server.host, remote_command(selection)]


def compose_request(history, prompt, frames, planning, model=MODEL):
    content = [{"type": "text", "text": prompt}]
    for name, data in frames.items():
        content.append({"type": "text", "text": "横梁相机" if name == "beam" else "腕部相机"})
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + data}})
    system = ("你是 Fast-RUA，负责视觉理解、机器人任务讨论和动作规划。"
              "使用用户当前输入和实际提供的图像，回答可以是任意语言。"
              "如图像无法确定实际位置或状态，请说明不确定性。"
              "界面只展示模型回复及规划建议，工具不会驱动机械臂。")
    messages = [{"role": "system", "content": system}, *history,
                {"role": "user", "content": content}]
    body = {"model": model, "messages": messages, "max_tokens": 1024,
            "temperature": 0.0, "top_p": 1.0, "stream": False,
            "chat_template_kwargs": {"enable_thinking": False}}
    if planning:
        body.update(tools=TOOLS, tool_choice="auto")
    return body


class Console(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Fast-RUA · 双相机推理")
        self.resize(1160, 760)
        self.setMinimumSize(850, 610)
        self.setStyleSheet(STYLE)
        self.history = []
        self.frames = {}
        self.camera_buffer = bytearray()
        self.task_buffer = bytearray()
        self.task_stderr = ""
        self.closing_after_task = False
        self.release_after_task = False
        self.service_buffer = ""
        self.gpu_memory = None
        self.key = None
        self.reply = None
        self.health_reply = None
        self.ready = False
        self.stopping_service = False
        self.pending_prompt = ""
        self.started_at = 0
        self.http = QNetworkAccessManager(self)
        self.http.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.service = QProcess(self)
        self.service.setProcessChannelMode(QProcess.MergedChannels)
        self.service.readyReadStandardOutput.connect(self.service_output)
        self.service.finished.connect(self.service_finished)
        self.service.errorOccurred.connect(self.service_error)
        self.camera = QProcess(self)
        self.camera.readyReadStandardOutput.connect(self.camera_output)
        self.camera.readyReadStandardError.connect(lambda: self.camera.readAllStandardError())
        self.camera.finished.connect(self.camera_finished)
        self.task = QProcess(self)
        self.task.readyReadStandardOutput.connect(self.task_output)
        self.task.readyReadStandardError.connect(self.task_error_output)
        self.task.finished.connect(self.task_finished)
        self.task.errorOccurred.connect(self.task_error)
        self.heartbeat_timer = QTimer(self)
        self.heartbeat_timer.timeout.connect(self.send_heartbeat)
        self.heartbeat_timer.start(3000)
        self.health_timer = QTimer(self)
        self.health_timer.timeout.connect(self.check_health)
        self.health_timer.start(1000)
        self.frame_timer = QTimer(self)
        self.frame_timer.timeout.connect(self.render_frames)
        self.frame_timer.start(200)
        self.build()
        QTimer.singleShot(0, self.start_cameras)

    def build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(13)
        header = QHBoxLayout()
        heading = QVBoxLayout()
        heading.addWidget(label("Fast-RUA", "title"))
        heading.addWidget(label("远程推理 · SAM3 本机 · 双视角", "muted"))
        header.addLayout(heading, 1)
        self.model_choice = QComboBox()
        self.model_choice.addItems(list(MODELS))
        self.model_choice.currentIndexChanged.connect(lambda _: self.history.clear())
        header.addWidget(self.model_choice)
        self.status = label("推理服务未启动", "status")
        header.addWidget(self.status)
        self.start = QPushButton("启动推理")
        self.start.setObjectName("primary")
        self.start.clicked.connect(self.start_service)
        header.addWidget(self.start)
        self.release = QPushButton("释放 GPU")
        self.release.clicked.connect(self.stop_service)
        self.release.setEnabled(False)
        header.addWidget(self.release)
        outer.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(14)
        camera_panel = QFrame()
        camera_panel.setObjectName("panel")
        left = QVBoxLayout(camera_panel)
        self.views = {}
        self.camera_status = {}
        for name, title in (("beam", "横梁相机"), ("wrist", "腕部相机")):
            bar = QHBoxLayout()
            bar.addWidget(label(title))
            status = label("等待画面", "muted")
            self.camera_status[name] = status
            bar.addStretch()
            bar.addWidget(status)
            left.addLayout(bar)
            view = label("相机未连接", "camera")
            view.setAlignment(Qt.AlignCenter)
            view.setMinimumSize(220, 130)
            view.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
            self.views[name] = view
            left.addWidget(view, 1)
        camera_button = QPushButton("重连相机")
        camera_button.clicked.connect(self.restart_cameras)
        left.addWidget(camera_button)
        body.addWidget(camera_panel, 5)

        conversation = QFrame()
        conversation.setObjectName("panel")
        right = QVBoxLayout(conversation)
        bar = QHBoxLayout()
        bar.addWidget(label("模型对话"))
        bar.addStretch()
        self.latency = label("—", "muted")
        bar.addWidget(self.latency)
        reset = QPushButton("新对话")
        reset.clicked.connect(self.clear_history)
        bar.addWidget(reset)
        right.addLayout(bar)
        self.chat = QTextBrowser()
        self.chat.setOpenExternalLinks(False)
        right.addWidget(self.chat, 1)
        options = QHBoxLayout()
        self.attach = QCheckBox("发送当前双相机 RGB")
        self.attach.setChecked(True)
        options.addWidget(self.attach)
        options.addStretch()
        self.mode = QComboBox()
        self.mode.addItems(["自由对话", "动作规划预览", "真机执行"])
        self.mode.setCurrentIndex(2)
        self.mode.currentIndexChanged.connect(self.mode_changed)
        options.addWidget(self.mode)
        right.addLayout(options)
        presets = QHBoxLayout()
        presets.addWidget(label("测试提示词", "muted"))
        self.prompt_choice = QComboBox()
        self.prompt_choice.addItem("选择测试任务", "")
        for name, prompt in TEST_PROMPTS:
            self.prompt_choice.addItem(name, prompt)
        self.prompt_choice.activated.connect(self.fill_prompt)
        presets.addWidget(self.prompt_choice, 1)
        right.addLayout(presets)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("输入任意文字，例如：灰盒里现在有什么？")
        self.input.setMaximumHeight(105)
        right.addWidget(self.input)
        controls = QHBoxLayout()
        self.action_hint = label("SAM3 · 通用真机工具", "muted")
        controls.addWidget(self.action_hint)
        controls.addStretch()
        self.cancel = QPushButton("取消请求")
        self.cancel.setEnabled(False)
        self.cancel.clicked.connect(self.cancel_request)
        controls.addWidget(self.cancel)
        self.send = QPushButton("执行任务")
        self.send.setObjectName("primary")
        self.send.setEnabled(False)
        self.send.clicked.connect(self.send_prompt)
        controls.addWidget(self.send)
        right.addLayout(controls)
        body.addWidget(conversation, 6)
        outer.addLayout(body, 1)
        self.mode_changed(self.mode.currentIndex())

    def append(self, speaker, text, detail=""):
        safe = html.escape(text).replace("\n", "<br>")
        self.chat.append(f'<p style="color:#82d8c3;font-weight:bold;margin-top:11px">{html.escape(speaker)}'
                         f' <span style="color:#92a7bc;font-weight:normal">{html.escape(detail)}</span></p>'
                         f'<p style="color:#e6edf4">{safe}</p>')
        self.chat.verticalScrollBar().setValue(self.chat.verticalScrollBar().maximum())

    def start_cameras(self):
        self.frames.clear()
        self.camera_buffer.clear()
        for name in self.views:
            self.views[name].clear()
            self.views[name].setText("等待相机")
            self.camera_status[name].setText("连接中")
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONPATH", str(CAMERA_WORK / "sdk"))
        env.insert("PYTHONDONTWRITEBYTECODE", "1")
        env.insert("XDG_CACHE_HOME", str(CAMERA_WORK / "cache"))
        self.camera.setProcessEnvironment(env)
        self.camera.start(PYTHON, ["-Bu", str(ROOT / "fast_rua_c6/console_camera.py")])

    def restart_cameras(self):
        if self.task.state() != QProcess.NotRunning:
            return
        if self.camera.state() != QProcess.NotRunning:
            self.camera.closeWriteChannel()
            if not self.camera.waitForFinished(3500):
                self.camera.kill()
                self.camera.waitForFinished(1000)
        self.start_cameras()

    def camera_output(self):
        self.camera_buffer.extend(bytes(self.camera.readAllStandardOutput()))
        while b"\n" in self.camera_buffer:
            line, _, remaining = self.camera_buffer.partition(b"\n")
            self.camera_buffer = bytearray(remaining)
            try:
                item = json.loads(line)
                name = item["camera"]
                if name not in self.views:
                    continue
                if "error" in item:
                    self.camera_status[name].setText("相机异常")
                    self.views[name].setText(item["error"])
                    self.frames.pop(name, None)
                else:
                    self.frames[name] = item
            except (ValueError, KeyError):
                continue

    def render_frames(self):
        for name, view in self.views.items():
            item = self.frames.get(name)
            if not item:
                continue
            age = time.monotonic() - item["time"]
            self.camera_status[name].setText("实时画面" if age < 2 else "画面暂停")
            pixmap = QPixmap()
            pixmap.loadFromData(QByteArray.fromBase64(item["jpeg"].encode("ascii")), "JPG")
            if not pixmap.isNull():
                view.setPixmap(pixmap.scaled(view.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def camera_finished(self, *_):
        for item in self.camera_status.values():
            item.setText("已断开")
        self.frames.clear()

    def start_service(self):
        if self.service.state() != QProcess.NotRunning:
            return
        self.key = secrets.token_hex(28)
        self.service_buffer = ""
        self.gpu_memory = None
        self.ready = False
        self.stopping_service = False
        self.start.setEnabled(False)
        self.model_choice.setEnabled(False)
        self.release.setEnabled(True)
        self.status.setText("模型加载中…")
        self.service.start("ssh", ssh_command(self.model_choice.currentText()))
        if not self.service.waitForStarted(2000):
            self.service_error()
            return
        self.service.write((self.key + "\n").encode("ascii"))

    def service_output(self):
        data = bytes(self.service.readAllStandardOutput()).decode("utf-8", "replace")
        self.service_buffer = (self.service_buffer + data)[-12000:]
        match = re.search(r"GPU_MEMORY (\d+) (\d+) (\d+)", self.service_buffer)
        if match:
            self.gpu_memory = tuple(map(int, match.groups()))
        if "MODEL_NOT_READY" in self.service_buffer:
            self.status.setText(self.download_status())
        elif "RUNTIME_NOT_READY" in self.service_buffer:
            self.status.setText("推理环境尚未就绪")
        elif "GPU_INSUFFICIENT" in self.service_buffer:
            self.status.setText(self.memory_status("显存不足"))
        elif "GPU_QUERY_FAILED" in self.service_buffer:
            self.status.setText("无法查询 GPU 显存")
        elif "CONSOLE_BUSY" in self.service_buffer:
            self.status.setText("已有推理会话")
        elif match and not self.ready:
            self.status.setText(self.memory_status("加载中"))

    def download_status(self):
        match=re.search(r"MODEL_DOWNLOAD (\d+) (\d+)",self.service_buffer)
        if match:
            current,total=map(int,match.groups())
            if total:
                return f"权重下载中 · {100*current/total:.0f}%"
        return "模型权重尚未下载完成"

    def memory_status(self, prefix):
        if self.gpu_memory is None:
            return prefix
        free, required, total = self.gpu_memory
        return f"{prefix} · 空闲 {free/1024:.1f} / 需要 {required/1024:.1f} GiB"

    def service_error(self, *_):
        self.status.setText("SSH 启动失败")
        self.start.setEnabled(True)
        self.model_choice.setEnabled(True)
        self.release.setEnabled(False)
        self.send.setEnabled(False)

    def service_finished(self, *_):
        self.ready = False
        self.key = None
        self.send.setEnabled(False)
        self.start.setEnabled(True)
        self.model_choice.setEnabled(True)
        self.release.setEnabled(False)
        if "MODEL_NOT_READY" in self.service_buffer:
            self.status.setText(self.download_status())
        elif "RUNTIME_NOT_READY" in self.service_buffer:
            self.status.setText("推理环境尚未就绪")
        elif "GPU_INSUFFICIENT" in self.service_buffer:
            self.status.setText(self.memory_status("显存不足"))
        elif "GPU_QUERY_FAILED" in self.service_buffer:
            self.status.setText("无法查询 GPU 显存")
        elif "CONSOLE_BUSY" in self.service_buffer:
            self.status.setText("已有推理会话")
        elif "CONSOLE_HEARTBEAT_EXPIRED" in self.service_buffer:
            self.status.setText("控制台连接超时，推理服务已释放")
        else:
            self.status.setText("推理服务已关闭")
        if self.reply:
            self.reply.abort()

    def stop_service(self):
        if self.task.state() != QProcess.NotRunning:
            self.release_after_task = True
            self.cancel_request()
            return
        self.ready = False
        self.send.setEnabled(False)
        self.stopping_service = True
        self.status.setText("正在释放 GPU…")
        if self.reply:
            self.reply.abort()
        if self.service.state() != QProcess.NotRunning:
            self.service.write(b"stop\n")
            self.service.closeWriteChannel()

    def send_heartbeat(self):
        if self.service.state() == QProcess.Running and not self.stopping_service:
            self.service.write(b"heartbeat\n")

    def check_health(self):
        if self.service.state() != QProcess.Running or self.health_reply or self.stopping_service:
            return
        req = QNetworkRequest(QUrl(f"http://127.0.0.1:{PORT}/health"))
        self.health_reply = self.http.get(req)
        self.health_reply.finished.connect(self.health_done)
        timer = QTimer(self.health_reply)
        timer.setSingleShot(True)
        timer.timeout.connect(self.health_reply.abort)
        timer.start(1500)

    def health_done(self):
        r = self.health_reply
        self.health_reply = None
        if self.service.state() == QProcess.Running and not self.stopping_service and r.error() == QNetworkReply.NoError:
            self.ready = True
            self.status.setText(self.model_choice.currentText()+" 在线")
            self.send.setEnabled(self.reply is None and self.task.state() == QProcess.NotRunning)
        elif self.ready:
            self.ready = False
            self.send.setEnabled(False)
            self.status.setText("推理连接中断")
        r.deleteLater()

    def clear_history(self):
        if self.reply or self.task.state() != QProcess.NotRunning:
            return
        self.history.clear()
        self.chat.clear()
        self.latency.setText("—")

    def send_prompt(self):
        prompt = self.input.toPlainText().strip()
        if not prompt or not self.ready or self.reply or self.task.state() != QProcess.NotRunning:
            return
        if self.mode.currentIndex() == 2:
            self.start_task(prompt)
            return
        frames = {}
        if self.attach.isChecked():
            for name in ("beam", "wrist"):
                item = self.frames.get(name)
                if not item or time.monotonic() - item["time"] > 2:
                    self.append("相机", "当前双相机画面不齐。可以重连相机，或取消附带图像后发送文本。")
                    return
                frames[name] = item["jpeg"]
        body = compose_request(self.history, prompt, frames, self.mode.currentIndex() == 1, MODELS[self.model_choice.currentText()][0])
        req = QNetworkRequest(QUrl(f"http://127.0.0.1:{PORT}/v1/chat/completions"))
        req.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
        req.setRawHeader(b"Authorization", ("Bearer " + self.key).encode("ascii"))
        self.pending_prompt = prompt
        self.started_at = time.monotonic()
        self.append("你", prompt, "双视角" if frames else "文本")
        self.input.clear()
        self.send.setEnabled(False)
        self.cancel.setEnabled(True)
        self.latency.setText("推理中…")
        self.reply = self.http.post(req, json.dumps(body, ensure_ascii=False).encode("utf-8"))
        self.reply.finished.connect(self.response_done)
        timer = QTimer(self.reply)
        timer.setSingleShot(True)
        timer.timeout.connect(self.reply.abort)
        timer.start(120000)

    def cancel_request(self):
        if self.task.state() != QProcess.NotRunning:
            self.task.closeWriteChannel()
            self.cancel.setEnabled(False)
            self.latency.setText("正在停止动作…")
            return
        if self.reply:
            self.reply.abort()

    def response_done(self):
        reply = self.reply
        self.reply = None
        duration = time.monotonic() - self.started_at
        self.send.setEnabled(self.ready)
        self.cancel.setEnabled(False)
        raw = bytes(reply.readAll())
        try:
            if reply.error() != QNetworkReply.NoError:
                if reply.error() == QNetworkReply.OperationCanceledError:
                    raise ValueError("请求已取消或超时")
                raise ValueError(reply.errorString())
            payload = json.loads(raw)
            message = payload["choices"][0]["message"]
            answer = message.get("content") or ""
            for call in message.get("tool_calls") or []:
                function = call["function"]
                try:
                    args = json.loads(function["arguments"])
                    value = json.dumps(args, ensure_ascii=False, indent=2)
                except (ValueError, TypeError):
                    value = str(function.get("arguments", ""))
                answer += "\n" + function["name"] + "\n" + value
            answer = answer.strip() or "模型未返回文本或工具调用。"
            usage = payload.get("usage") or {}
            detail = f"{duration:.2f} 秒 · {usage.get('completion_tokens', 0)} tokens"
            self.latency.setText(detail)
            self.append("Fast-RUA "+self.model_choice.currentText(), answer, detail)
            self.history.extend([{"role": "user", "content": self.pending_prompt},
                                 {"role": "assistant", "content": answer}])
        except (ValueError, KeyError, IndexError, TypeError) as error:
            self.latency.setText("请求未完成")
            self.append("推理服务", str(error))
        finally:
            reply.deleteLater()

    def fill_prompt(self, index):
        prompt = self.prompt_choice.itemData(index)
        if prompt and self.task.state() == QProcess.NotRunning:
            self.input.setPlainText(prompt)
            self.input.setFocus()

    def mode_changed(self, index):
        real = index == 2
        self.send.setText("执行任务" if real else "发送")
        self.action_hint.setText("SAM3 · 通用真机工具" if real else "动作规划仅预览")
        self.attach.setEnabled(not real)

    def start_task(self, prompt):
        # The task worker owns both cameras while executing. Transfer
        # ownership from the preview process before opening RGB-D streams.
        if self.camera.state() != QProcess.NotRunning:
            self.camera.closeWriteChannel()
            if not self.camera.waitForFinished(4000):
                self.camera.kill()
                self.camera.waitForFinished(1000)
        self.frames.clear()
        self.task_buffer.clear()
        self.task_stderr = ""
        self.pending_prompt = prompt
        self.append("你", prompt, "真机执行")
        self.input.clear()
        self.send.setEnabled(False)
        self.cancel.setEnabled(True)
        self.cancel.setText("停止任务")
        self.mode.setEnabled(False)
        self.latency.setText("正在观察场景…")
        env = QProcessEnvironment.systemEnvironment()
        work = ROOT / ".isaacsim-local/fast-rua"
        env.insert("PYTHONPATH", os.pathsep.join([str(CAMERA_WORK / "sdk"),str(work/"deps"),str(work/"upstream/harness/src"),str(ROOT),str(ROOT/"fast_rua_c6")]))
        env.insert("FAST_RUA_WORK", str(work))
        env.insert("HF_HOME", str(work/"cache/hf"))
        env.insert("HF_HUB_OFFLINE", "1")
        env.insert("XDG_CACHE_HOME", str(work/"cache"))
        env.insert("PYTHONDONTWRITEBYTECODE", "1")
        env.insert("RUA_PORT", str(PORT))
        env.insert("RUA_MODEL", MODELS[self.model_choice.currentText()][0])
        env.insert("VLLM_API_KEY", self.key)
        env.insert("RUA_ENDPOINT", f"http://127.0.0.1:{PORT}")
        self.task.setProcessEnvironment(env)
        self.task.start(PYTHON, ["-Bu", str(ROOT / "fast_rua_c6/general_task.py")])
        if self.task.waitForStarted(2000):
            self.task.write((prompt.replace("\r", "").replace("\n", " ") + "\n").encode("utf-8"))
        else:
            self.task_error()

    def task_output(self):
        self.task_buffer.extend(bytes(self.task.readAllStandardOutput()))
        while b"\n" in self.task_buffer:
            line, _, remaining = self.task_buffer.partition(b"\n")
            self.task_buffer = bytearray(remaining)
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if "camera" in item:
                if item["camera"] in self.views and "jpeg" in item:
                    self.frames[item["camera"]] = item
                continue
            event = item.get("event")
            text = item.get("text", "")
            if event == "decision":
                self.append("Fast-RUA "+self.model_choice.currentText(), text, f"{item.get('seconds', 0):.2f} 秒")
            elif event == "tool_result":
                self.append("工具反馈", text)
            elif event == "done" or event == "error":
                self.append("执行反馈", text)
                self.latency.setText(text[:60])
            elif event in ("phase", "scene"):
                self.latency.setText(text[:70])
                if event == "phase":
                    self.append("控制程序", text)

    def task_error_output(self):
        data = bytes(self.task.readAllStandardError()).decode("utf-8", "replace").strip()
        if data:
            self.task_stderr = (self.task_stderr + "\n" + data)[-12000:]

    def task_error(self, *_):
        self.append("执行进程", self.task.errorString())
        if self.task.state() == QProcess.NotRunning:
            self.task_finished()

    def task_finished(self, *status):
        self.task_output()
        self.task_error_output()
        if status and status[0] and self.task_stderr:
            self.append("执行进程", self.task_stderr[-1200:])
        self.cancel.setText("取消请求")
        self.mode_changed(self.mode.currentIndex())
        self.cancel.setEnabled(False)
        self.mode.setEnabled(True)
        self.send.setEnabled(self.ready)
        if self.release_after_task:
            self.release_after_task = False
            self.stop_service()
        if self.closing_after_task:
            QTimer.singleShot(0, self.close)
        else:
            self.start_cameras()

    def closeEvent(self, event):
        if self.task.state() != QProcess.NotRunning:
            self.closing_after_task = True
            self.cancel_request()
            event.ignore()
            return
        self.heartbeat_timer.stop()
        self.health_timer.stop()
        self.frame_timer.stop()
        self.stop_service()
        for process, timeout in ((self.camera, 4000), (self.service, 12000)):
            if process.state() != QProcess.NotRunning:
                process.closeWriteChannel()
                if not process.waitForFinished(timeout):
                    process.terminate()
                    if not process.waitForFinished(2000):
                        process.kill()
                        process.waitForFinished(1000)
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Console()
    window.show()
    sys.exit(app.exec_())
