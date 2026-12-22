#!/usr/bin/python3 -B
"""Local desktop launcher and live readout for the right C6."""
from datetime import datetime
import fcntl
import json
import math
from pathlib import Path
import sys
import time

from PyQt5.QtCore import Qt, QTimer, QUrl, QProcess
from PyQt5.QtGui import QIcon, QDesktopServices
from PyQt5.QtWidgets import (QApplication, QWidget, QFrame, QLabel, QVBoxLayout,
                             QHBoxLayout, QPushButton, QCheckBox, QPlainTextEdit,
                             QProgressBar, QMessageBox, QSizePolicy, QDialog, QSlider,
                             QSpinBox, QDoubleSpinBox, QComboBox, QFileDialog)

from panel_runtime import DATA, HERE, MODES, Runtime, sim_row
from pico_settings import Settings
from panel_tracking import Scope, SERIES, latest_grip, delay_ms

MINT, BLUE, GOLD, MUTED, RED = "#5be2c2", "#77acff", "#ffbd69", "#9daebf", "#ff8586"
STYLE = """
QWidget { font: 14px "Noto Sans CJK SC"; color:#edf3f7; background:transparent; }
#window, QDialog { background:#10161d; }
QComboBox { background:#111c26; padding:5px 10px; border-radius:6px; border:1px solid #405269; }
QComboBox QAbstractItemView { background:#162332; selection-background-color:#2a5160; }
QComboBox:disabled { color:#96aabd; }
QSpinBox, QDoubleSpinBox { border:1px solid #405269; background:#101820; border-radius:6px;
           font:600 16px "DejaVu Sans Mono"; padding:6px 8px; }
QSpinBox:focus, QDoubleSpinBox:focus { border-color:#5be2c2; }
QDoubleSpinBox:disabled { color:#738596; }
QSlider:horizontal { min-height:22px; }
QSlider::groove:horizontal { background:#344354; border-radius:3px; height:6px; }
QSlider::sub-page:horizontal { background:#5be2c2; border-radius:3px; }
QSlider::handle:horizontal { background:#d3fff4; width:16px; margin:-5px 0; border-radius:8px; }
QFrame#card { border:1px solid #2b3642; border-radius:15px; background:#19222c; }
QPushButton { font-weight:600; border-radius:8px; border:1px solid #3b4a58;
              background:#253240; padding:7px 14px; min-height:22px; }
QPushButton:hover { background:#324354; border-color:#5a7184; }
QPushButton:pressed { background:#15212b; }
QPushButton:disabled { color:#738596; background:#1d2833; border-color:#2b3947; }
QPushButton#go:enabled { background:#5be2c2; border:0; color:#102f2c; }
QPushButton#go:hover:enabled { background:#82efd6; }
QPushButton#stop:enabled { background:#ff8586; border:0; color:#38181e; }
QPushButton#stop:hover:enabled { background:#ffa4a5; }
QPushButton#go, QPushButton#stop { font-size:17px; }
QPlainTextEdit { font-size:13px; color:#bfccda; border:0; selection-background-color:#285d63; }
QCheckBox { spacing:9px; }
QCheckBox:disabled { color:#afbecc; }
QCheckBox::indicator { width:16px; height:16px; border:1px solid #687888; border-radius:4px; }
QCheckBox::indicator:checked { background:#5be2c2; border:3px solid #21383b; width:12px; height:12px; }
QProgressBar { background:#303f4e; border:0; border-radius:3px; max-height:6px; min-height:6px; }
QProgressBar::chunk { background:#5be2c2; border-radius:3px; }
QScrollBar:vertical { background:#19222c; width:8px; }
QScrollBar::handle:vertical { background:#405269; border-radius:4px; min-height:15px; }
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0; }
QToolTip { background:#263849; color:white; border:1px solid #476174; padding:5px; }
"""


def label(text="", size=14, color="#edf3f7", weight=400, mono=False):
    item = QLabel(text)
    item.setTextFormat(Qt.PlainText)
    family = '"DejaVu Sans Mono"' if mono else '"Noto Sans CJK SC"'
    item.setStyleSheet(f"font: {weight} {size}px {family}; color:{color};")
    return item


def button(title, on_click, name=""):
    b = QPushButton(title)
    b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.NoFocus)
    b.clicked.connect(on_click)
    return b


def line(layout, *items, gap=12):
    row = QHBoxLayout()
    row.setSpacing(gap)
    for obj in items:
        if obj is None:
            row.addStretch()
        else:
            row.addWidget(obj)
    layout.addLayout(row)
    return row


def card(parent, stretch=0, pad=20):
    box = QFrame()
    box.setObjectName("card")
    layout = QVBoxLayout(box)
    layout.setContentsMargins(pad, pad, pad, pad)
    layout.setSpacing(11)
    parent.addWidget(box, stretch)
    return layout


class SettingsPage(QDialog):
    def __init__(self, panel):
        super().__init__(panel)
        self.rt = panel.rt
        self.setWindowTitle("遥操参数")
        self.setMinimumWidth(540)
        main = QVBoxLayout(self)
        main.setContentsMargins(24, 22, 24, 22)
        main.setSpacing(10)
        line(main, label("遥操参数", 22, weight=700), None, label("下次会话生效", 13, MINT))
        self.fields = {}
        self.examples = {}
        for name, title, low, high, suffix in [
                ("translation", "平移倍率  ·  XYZ 共用", 0, 100, " %"),
                ("rotation", "转腕倍率", 0, 100, " %"),
                ("hz", "规划频率", 1, 30, " Hz")]:
            box = card(main, pad=12)
            value, slider = QSpinBox(), QSlider(Qt.Horizontal)
            value.setRange(low, high)
            value.setSuffix(suffix)
            value.setButtonSymbols(QSpinBox.NoButtons)
            value.setAlignment(Qt.AlignCenter)
            value.setFixedWidth(106)
            slider.setRange(low, high)
            slider.valueChanged.connect(value.setValue)
            value.valueChanged.connect(slider.setValue)
            example = label("", 13, MUTED)
            line(box, label(title, 16, weight=600), None, value)
            line(box, label(str(low), 12, MUTED), slider, label(str(high), 12, MUTED))
            box.addWidget(example)
            self.fields[name] = value
            self.examples[name] = example
        for field in self.fields.values():
            field.valueChanged.connect(self.preview)
        axes = card(main, pad=12)
        self.aligned = QCheckBox("按自然伸手方向标定水平移动")
        self.aligned.toggled.connect(self.preview)
        axes.addWidget(self.aligned)
        self.forward, self.right = QDoubleSpinBox(), QDoubleSpinBox()
        for field in (self.forward, self.right):
            field.setRange(-180, 180)
            field.setSingleStep(.5)
            field.setButtonSymbols(QSpinBox.NoButtons)
            field.setSuffix("°")
            field.setAlignment(Qt.AlignCenter)
            field.setFixedWidth(116)
        line(axes, label("前伸角"), self.forward, None, label("右移角"), self.right)
        self.axes_note = label("", 13, MUTED)
        axes.addWidget(self.axes_note)
        self.load(self.rt.settings)
        main.addWidget(label("RMPflow 固定 20 Hz。频率设置仅用于雅可比逆解，不改控制柜倍率。", 13, MUTED))
        self.defaults = button("恢复默认", lambda: self.load(Settings()))
        self.save = button("保存参数", self.apply, "go")
        self.save.setDefault(True)
        line(main, self.defaults, None, button("取消", self.reject), self.save)

    def load(self, settings):
        self.forward.setValue(settings.forward_deg)
        self.right.setValue(settings.right_deg)
        self.aligned.setChecked(settings.table_aligned)
        for name, field in self.fields.items():
            field.setValue(getattr(settings, name))
        self.preview()

    def preview(self):
        xyz, wrist, hz = (field.value() for field in self.fields.values())
        aligned = self.aligned.isChecked()
        self.forward.setEnabled(aligned)
        self.right.setEnabled(aligned)
        self.axes_note.setText("方向固定在 PICO 坐标系。重新定中心后，请先核对方向。" if aligned else
                               "按握住侧键时的头显朝向对齐。勾选后可分别调整两个方向。")
        self.examples["translation"].setText(f"沿单轴移动 100 mm，指尖目标移动 {xyz} mm")
        self.examples["rotation"].setText(f"手柄转动 20°，工具目标转动 {wrist/5:g}°")
        self.examples["hz"].setText(f"每 {1000/hz:.1f} ms 规划一组目标")

    def apply(self):
        try:
            self.rt.save_settings(Settings(table_aligned=self.aligned.isChecked(),
                                           forward_deg=self.forward.value(), right_deg=self.right.value(),
                                           **{k:v.value() for k,v in self.fields.items()}))
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "参数未保存", str(exc))
            return
        self.accept()


class Panel(QWidget):
    def __init__(self):
        super().__init__()
        self.rt = Runtime(self)
        self.setObjectName("window")
        self.setWindowTitle("C6 遥操作台  ·  PICO")
        self.setWindowIcon(QIcon(str(HERE/"pico_panel.svg")))
        self.setStyleSheet(STYLE)
        self.resize(1190, 930)
        self.record = []
        self.record_path = None
        main = QVBoxLayout(self)
        main.setContentsMargins(24, 19, 24, 17)
        main.setSpacing(15)
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(42, 42))
        self.service = button("启动服务", self.rt.toggle_service)
        self.edit = button("参数设置", self.edit_settings)
        self.edit.setToolTip("结束会话后可调整平移、转腕倍率、规划频率和方向标定")
        self.pc = label("●  PC Service 未启动", 13, MUTED)
        line(main, logo, label("C6 遥操作台", 23, weight=700),
             label("右臂    /    PICO    +    AG-105", 13, MUTED), None, self.pc, self.service, self.edit)

        body = QHBoxLayout()
        main.addLayout(body, 1)
        body.setSpacing(15)
        left = card(body)
        left.parentWidget().setFixedWidth(345)
        self.state = label("未启动", 26, weight=700)
        self.badge = label("待机", 13)
        line(left, self.state, None, self.badge)
        self.hint = label("", 14, MUTED)
        self.hint.setWordWrap(True)
        self.hint.setMinimumHeight(60)
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        left.addWidget(self.hint)
        left.addStretch(1)
        line(left, label("右臂地址", 14, MUTED), None, label("192.168.6.7", 15, mono=True))
        self.parameters = []
        for key in ("平移倍率", "转腕倍率", "规划频率", "水平方向"):
            value = label("", 15, mono=key != "水平方向")
            self.parameters.append(value)
            line(left, label(key, 14, MUTED), None, value)
        self.planner = QComboBox()
        self.planner.addItems(["RMPflow  ·  黎曼运动策略", "雅可比逆解  ·  手臂与夹爪"])
        self.planner.setToolTip("真机、只读和离线演示的规划器。Isaac Sim 始终使用 RMPflow 组合参数。")
        self.planner.setMinimumWidth(215)
        line(left, label("规划器",14,MUTED), None, self.planner)
        self.grasp = QCheckBox("允许夹取玩偶")
        self.grasp.setChecked(True)
        self.grasp.setToolTip("关闭后仍可用扳机开合，检测到夹持时结束跟随。")
        left.addWidget(self.grasp)
        self.note = label("", 13, MUTED)
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(49)
        left.addWidget(self.note)
        left.addStretch(1)
        self.sim = button("启动 Isaac Sim  ·  右臂与夹爪", lambda: self.launch("sim"), "go")
        self.sim.setFixedHeight(43)
        left.addWidget(self.sim)
        self.go = button("启动真机跟随", lambda: self.launch("follow"))
        self.go.setToolTip("连接真实右臂，握住侧键后可发送运动指令。")
        self.stop = button("停止跟随", self.rt.stop, "stop")
        for b in (self.go, self.stop):
            b.setFixedHeight(40)
            left.addWidget(b)
        self.shadow = button("只读联调", lambda: self.launch("shadow"))
        self.demo = button("离线演示", lambda: self.launch("timed-demo"))
        line(left, self.shadow, self.demo)
        right = QVBoxLayout()
        right.setSpacing(15)
        body.addLayout(right, 1)
        plot = card(right, 1, 17)
        self.source = label("等待数据", 12, MUTED)
        line(plot, label("跟随对比", 18, weight=700), label("单次握持  ·  最近 6 秒",12,MUTED),
             None, self.source)
        line(plot, *[label(mark+"  "+title,14,color,600) for mark,(_,title,color) in
                     zip(("━","┅","━"), SERIES)], None, label("悬停查看同一时刻的数值",12,MUTED))
        self.plots = []
        for name,unit,options in [("指尖位移","mm",["合位移","X 左右","Y 前后","Z 上下"]),
                                  ("夹爪朝向","deg",["总转角","绕 X","绕 Y","绕 Z"])]:
            pick = QComboBox()
            pick.addItems(options)
            pick.setMinimumWidth(97)
            pick.setToolTip("朝向为相对接管时的旋转向量，沿工位三轴分解。手柄为握键朝向对齐后的原始输入。")
            legend=[label("—",15,color,600,True) for _,_,color in SERIES]
            scope=Scope(unit)
            line(plot,label(name+"  /  "+("mm" if unit=="mm" else "°"),15,weight=600),pick,None,*legend,gap=17)
            plot.addWidget(scope,1)
            self.plots.append((scope,pick,legend))
        stats=QHBoxLayout()
        self.metrics=[]
        for title in ("位置差 / mm","朝向差 / °","平移滞后 / ms","转腕滞后 / ms"):
            slot=QVBoxLayout()
            slot.setSpacing(1)
            slot.addWidget(label(title,13,MUTED))
            value=label("—",21,mono=True)
            value.setToolTip("差值取三维距离和姿态夹角。滞后估算对齐最近 1.5 秒的目标与反馈，每 25 ms 比较一次。数据不足或不可靠时留空。")
            self.metrics.append(value)
            slot.addWidget(value)
            stats.addLayout(slot,1)
        plot.addLayout(stats)
        self.last_key = None
        self.review_bar = QWidget()
        playback = QHBoxLayout(self.review_bar)
        playback.setContentsMargins(0,0,0,0)
        self.elapsed = label("",13,BLUE,mono=True)
        self.scrub = QSlider(Qt.Horizontal)
        self.scrub.valueChanged.connect(self.refresh)
        playback.addWidget(self.elapsed)
        playback.addWidget(self.scrub,1)
        playback.addWidget(button("退出回看", self.leave_review))
        plot.addWidget(self.review_bar)
        self.review_bar.hide()
        inputs = card(right, 0, 17)
        self.head = label("手柄未连接", 13, MUTED)
        line(inputs, label("右手柄与夹爪", 16, weight=700), None, self.head)
        self.bars = []
        meters = QHBoxLayout()
        meters.setSpacing(22)
        for caption in ("侧键", "扳机", "夹爪开度"):
            col = QVBoxLayout()
            val, bar = label("—"), QProgressBar()
            bar.setTextVisible(False)
            line(col, label(caption, 13, MUTED), None, val)
            col.addWidget(bar)
            meters.addLayout(col,1)
            self.bars.append((val, bar))
        inputs.addLayout(meters)
        self.performance = label("", 12, MUTED)
        inputs.addWidget(self.performance)
        footer = card(main, 0, 14)
        self.open_dir = button("打开记录", self.open_folder)
        self.review = button("回看曲线", self.choose_record)
        self.review.setStyleSheet("padding: 1px 10px; font-size:12px")
        self.open_dir.setStyleSheet("padding: 1px 10px; font-size:12px")
        line(footer, label("运行记录", 15, weight=600), None,
             label("Esc  结束会话     ·     软件停止不能替代现场急停", 12, MUTED), self.review, self.open_dir)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(200)
        self.log.setFixedHeight(52)
        footer.addWidget(self.log)
        self.rt.message.connect(self.log_event)
        self.rt.changed.connect(self.refresh)
        self.planner.currentIndexChanged.connect(self.refresh)
        for _,pick,_ in self.plots:
            pick.currentIndexChanged.connect(self.refresh)
        self.log_event("启动真机跟随会连接控制柜。回看曲线和离线演示不连接设备。")
        if self.rt.settings_error:
            self.log_event(self.rt.settings_error)
        self.refresh()

    def launch(self, mode):
        self.leave_review()
        self.rt.start(mode, self.grasp.isChecked(), rmpflow=self.planner.currentIndex()==0)

    def leave_review(self):
        self.record = []
        self.record_path = None
        self.review_bar.hide()
        self.last_key = None
        self.refresh()

    def choose_record(self):
        folder = self.rt.folder or DATA/"review"
        name,_ = QFileDialog.getOpenFileName(self,"选择带跟随数据的记录",str(folder if folder.exists() else DATA),
                                             "轨迹记录 (*.jsonl)")
        if name:
            self.load_record(Path(name))

    def load_record(self, path):
        if self.rt.mode:
            return
        try:
            rows = []
            with path.open() as stream:
                for line in stream:
                    row = json.loads(line)
                    if "pico" in row:
                        row = sim_row(row)
                    point = row.get("tracking")
                    if not point:
                        continue
                    vectors = [point[key+"_"+unit] for key,_,_ in SERIES for unit in ("mm","deg")]
                    if (not all(len(v)==3 for v in vectors) or len(row["input"])<6 or
                            not all(math.isfinite(x) for x in [
                                row["started"], row["actual_mm"], *row["input"][3:5], point["grip_id"],
                                point["distance_mm"], point["error_deg"], *(x for v in vectors for x in v)])):
                        raise ValueError("轨迹数据格式错误")
                    rows.append(row)
            if not rows:
                raise ValueError("没有可比较的握持数据，请选择新版 trace.jsonl 或仿真轨迹。")
            session = path.with_name("session.json")
            self.record_mode = "sim" if "pads" in rows[0] else json.loads(session.read_text())["mode"]
            if self.record_mode == "replay":
                self.record_mode = "timed-demo"
            if self.record_mode not in MODES or (self.record_mode != "sim" and
                    not all("index" in r and "cabinet" in r for r in rows)):
                raise ValueError("不支持的记录类型")
            self.record = rows
            self.record_path = path
            self.last_key = None
            self.scrub.blockSignals(True)
            self.scrub.setRange(0,len(rows)-1)
            self.scrub.setValue(min(110,len(rows)-1))
            self.scrub.blockSignals(False)
            self.review_bar.show()
            self.refresh()
            self.log_event(f"只读回看   {path.parent.name} / {path.name}    ·    拖动时间轴查看握持片段")
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            self.leave_review()
            self.log_event(f"无法回看这份记录  {exc}")

    def edit_settings(self):
        page = SettingsPage(self)
        page.exec_()
        page.deleteLater()

    def log_event(self, text):
        self.log.appendPlainText(datetime.now().strftime("%H:%M:%S") + "    " + text)

    def open_folder(self):
        folder = self.record_path.parent if self.record_path else self.rt.folder or DATA
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def status(self, rt, row, demo):
        if self.record:
            return "历史回看", "当前只显示历史数据。拖动时间轴查看手柄、目标和夹爪反馈。", BLUE
        if rt.mode == "sim":
            if rt.stopping:
                return "关闭仿真", "等待 Isaac Sim 退出。", GOLD
            if rt.problem:
                return "仿真暂停", "查看记录，使用仿真窗口 Reset 或结束会话。", RED
            if not row or row["mode"] == "PREPARE":
                return "启动仿真", "加载工位和 RMPflow，未连接控制柜。", BLUE
            if not row["input"] or time.monotonic()-row["input"][0]*1e-9 > .5:
                return "等待手柄", "仅控制仿真。请检查 Head、Controller 和 Send。", GOLD
            return {"FOLLOW":"仿真跟随","MATCH":"匹配开度","RELEASE":"等待松键"}.get(row["mode"],"仿真保持"), "右侧键控制跟随，扳机控制夹爪。未连接控制柜。", MINT
        if rt.stopping:
            if rt.mode != "follow":
                return "正在结束", "等待会话退出。", GOLD
            if time.monotonic()-rt.stop_time > 3:
                return "等待停机确认", "控制程序尚未返回。请松开侧键，核实真机状态，必要时使用现场急停。", RED
            return "正在停止", "等待控制程序退出，请保持侧键松开。", GOLD
        if rt.problem:
            return "运行异常", "请查看下方记录。核实设备状态后再手动启动。", RED
        if not rt.mode:
            return rt.stage, "头显连接本机，开启 Head、Controller 和 Send。让手柄保持在头显摄像头视野内。", MUTED
        if not row:
            return rt.stage, ("模拟控制柜，未连接真机。" if demo else
                              "请松开侧键，在头显中连接本机并开启 Head、Controller、Send。"), GOLD
        if time.monotonic()-rt.trace.received > max(1., 1.5*rt.settings.period):
            return "反馈未更新", "未收到新的控制帧，无法确认设备状态。", RED
        if demo:
            return "离线演示", "模拟手臂与夹爪数据，未连接真机。", BLUE
        if rt.mode == "shadow":
            return "只读联调", "只计算候选目标，不发运动指令。位置差和朝向差不能代表跟随精度。", BLUE
        hand = row["input"]
        if not hand or time.monotonic() - hand[0]*1e-9 > .5 or row["kind"] == "wait_input":
            return "等待手柄", "输入中断期间不发新目标。请松开侧键，检查头显发送状态。", GOLD
        if row["mode"] == "RELEASE" or row["kind"] == "stop":
            return "等待松键", "请松开侧键，等待机械臂停稳后再接管。", GOLD
        if hand[6] is None:
            return "缺少朝向", "请开启 Head 并重新握住侧键。", GOLD
        if row["mode"] == "HOLD":
            return "等待接管", "真机写入已启用。面向桌内，握住右侧键开始跟随。", MINT
        if row["kind"] == "wait_feedback":
            return "等待反馈", "本帧未发新手臂点，继续按最新手势插值。", GOLD
        if row["kind"] in ("slot","start"):
            return "正在接管", "建立连续透传，松开侧键取消。", MINT
        if row.get("gripper", {}).get("0x0201") == 3:
            if row.get("jaw_command") == 995:
                return "正在张爪", "手臂继续跟随。等待夹爪反馈。", GOLD
            return "物体掉落", ("手臂继续跟随。完全松开扳机张爪，再扣扳机补抓。" if row["release_armed"] else
                            "手臂继续跟随。扳机扣到底再松开张爪，然后手动补抓。"), GOLD
        if row["held"]:
            return "已夹住", ("完全松开扳机即可放下。" if row["release_armed"] else
                           "保持夹持。放下时，握住侧键，扳机扣到底再完全松开。"), MINT
        return "跟随中", "正在控制真机。松开侧键停止跟随，扳机控制夹爪开度。", MINT

    def refresh(self):
        rt = self.rt
        active = bool(rt.mode)
        service = rt.service.state() != QProcess.NotRunning
        self.service.setText("关闭服务" if service else "启动服务")
        self.service.setEnabled(not active and not rt.service_stopping and not rt.closing)
        self.pc.setText("●  PC Service " + ("关闭中" if rt.service_stopping else
                        "就绪" if rt.ready else "启动中" if service else "未启动"))
        self.pc.setStyleSheet("font-size:13px;color:" + (MINT if rt.ready else MUTED))
        config = rt.settings
        rmp = self.planner.currentIndex()==0 or rt.mode=="sim"
        self.planner.setEnabled(not active and not rt.closing)
        self.grasp.setVisible(rt.mode not in ("sim","timed-demo"))
        self.note.setText("仿真使用 RMPflow，扳机控制开合。" if rt.mode=="sim" else
                          "空夹接管时立即按扳机位置开合。夹住后保持握键，扳机扣到底再松开即可放下。")
        self.go.setText("启动真机跟随  ·  右臂与夹爪")
        direction = "伸手标定" if config.table_aligned else "头显朝向"
        for widget,value in zip(self.parameters, (f"{config.translation} %", f"{config.rotation} %",
                                                  "20 Hz" if rmp else f"{config.hz} Hz", direction)):
            widget.setText(value)
        for b in (self.sim, self.go, self.grasp, self.shadow, self.demo, self.edit):
            b.setEnabled(not active and not rt.closing and not rt.service_stopping)
        self.stop.setEnabled(active and not rt.stopping)
        self.stop.setText("结束仿真" if rt.mode=="sim" else "结束会话" if rt.mode in ("shadow","timed-demo") else "停止跟随")
        self.open_dir.setEnabled(DATA.is_dir())
        self.review.setEnabled(not active)
        trace = rt.trace
        mode = self.record_mode if self.record else rt.last_mode
        rows = trace.rows
        cursor = self.scrub.value()
        if self.record:
            rows = self.record[max(0,cursor-240):cursor+1]
            self.elapsed.setText(f"{rows[-1]['started']-self.record[0]['started']:.1f} / {self.record[-1]['started']-self.record[0]['started']:.1f} s")
        row = rows[-1] if rows else None
        demo = mode == "timed-demo"
        text, hint, color = self.status(rt, row, demo)
        self.state.setText(text)
        self.hint.setText(hint)
        self.badge.setText("仅回看" if self.record else "模拟柜" if demo and active else MODES.get(rt.mode, "未接管"))
        self.badge.setStyleSheet(f"font-size:12px; padding:4px 8px; border-radius:6px; color:{color}; background:#101820")
        sim = mode=="sim"
        key=(id(trace), trace.offset, mode, cursor, active, *(pick.currentIndex() for _,pick,_ in self.plots))
        if key != self.last_key:
            self.last_key=key
            points=latest_grip(rows)
            last=points[-1][1] if points else {}
            self.source.setText(("历史" if self.record else "当前" if active and row and row.get("tracking") else "最近握持")+
                                "  ·  "+MODES.get(mode,"记录") if points else "等待数据")
            for scope,pick,legend in self.plots:
                scope.set_data(points,pick.currentIndex()-1)
                for i,widget in enumerate(legend):
                    widget.setText(f"{scope.data[-1][1][i]:.1f}" if points else "—")
            errors=[last.get("distance_mm"),last.get("error_deg")]
            delays=[delay_ms(points,unit) if mode!="shadow" else None for unit in ("mm","deg")]
            for i,(widget,val) in enumerate(zip(self.metrics,errors+delays)):
                widget.setText("—" if val is None else f"{val:.1f}" if i<2 else f"≈ {val}")
            hz=trace.hz(config.period)
            times=[r["arm_ack_ms"] for r in list(trace.rows)[-20:] if r["arm_ack_ms"] is not None]
            speed=f"{hz:.1f}" if hz else "—"
            ack=f"{sum(times)/len(times):.1f}" if times else "—"
            self.performance.setText("等待会话数据" if not row else "仿真时间  ·  20 Hz 规划    /    240 Hz 物理" if sim else
                f"历史记录   ·   第 {row['index']} 帧    /    控制柜模式 {row['cabinet']}" if self.record else
                f"发点 {speed} Hz     ·     应答 {ack} ms     ·     共 {trace.count} 点     ·     柜模式 {row['cabinet'] if row else '—'}")
        hand = row and row["input"]
        if self.record:
            self.head.setText("历史输入  ·  "+MODES.get(mode,"记录"))
        elif not active:
            self.head.setText("上轮末帧" if row else "等待连接")
        elif sim:
            self.head.setText(f"仿真  ·  {row['pads']} 侧指垫接触" if hand else "等待仿真输入")
        elif demo:
            self.head.setText("模拟输入")
        elif not hand or time.monotonic()-hand[0]*1e-9 > .5:
            self.head.setText("等待新输入")
        else:
            self.head.setText(("头显已同步" if hand[6] is not None else "缺少 Head") +
                              "   ·   " + {0:"运动中",1:"到位",2:"已夹住",3:"掉落"}.get(row["gripper"]["0x0201"],"未知"))
        for idx, (val,bar) in enumerate(self.bars):
            if idx == 2 and row:
                v = row["actual_mm"]
                val.setText(f"{v:.1f} mm")
                bar.setValue(round(100*v/145))
            elif idx < 2 and hand:
                v = round(hand[idx+3]*100)
                val.setText(f"{v} %")
                bar.setValue(v)
            else:
                val.setText("—")
                bar.setValue(0)
        if rt.closing and not active and not service:
            QTimer.singleShot(0,self.close)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.rt.stop()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        if self.rt.mode or self.rt.service.state() != QProcess.NotRunning:
            event.ignore()
            self.rt.shutdown()
        else:
            event.accept()


def main():
    app = QApplication(sys.argv)
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA/"panel.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            QMessageBox.information(None,"C6 遥操作台","遥操作台已打开，请切换到已有窗口。")
            return
        panel = Panel()
        if len(sys.argv) == 3 and sys.argv[1] == "--review":
            panel.load_record(Path(sys.argv[2]))
        panel.show()
        sys.exit(app.exec_())


if __name__ == "__main__":
    main()
