"""Local continuous dictation for the 5G window. No motion API or queued tasks."""
import json
import math
from pathlib import Path
import sys
import time

from PyQt5.QtCore import QEvent, QProcess, QTimer, Qt
from PyQt5.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QProgressBar, QPushButton
import console as ui

WORKER = Path(__file__).with_name("usb_speech.py")
COUNTDOWN = 2.0


class VoiceConsole(ui.Console):
    def build(self):
        super().build()
        self.worker = self.pending = None
        self.in_task = self.exiting = self.internal_edit = False
        self.resume_until = self.health_at = self.meter_at = 0.
        self.next_voice_turn = self.interrupted = False
        self.safety_hold = False
        self.quiet = 0
        self.muted_at = None
        self.rounds = 0
        self.listen = QPushButton("开启连续语音")
        self.listen.setCheckable(True)
        self.listen.setToolTip("绿联 CM564 · 本机识别。免按键模式请先静音，开麦说话，再按静音。")
        self.listen.toggled.connect(self.switch)
        self.handsfree = QCheckBox("免按键执行")
        self.handsfree.setStyleSheet("QCheckBox{background:transparent} QCheckBox:disabled{color:#8197ad}"
                                     "QCheckBox::indicator{border:1px solid #678196;border-radius:3px;"
                                     "width:13px;height:13px} QCheckBox::indicator:checked{background:#65dfc0}")
        self.handsfree.setToolTip("勾选后可直接执行真机任务。现场须有人看护、急停可用。开麦说话，静音 2 秒后自动提交原文。")
        self.handsfree.clicked.connect(self.arm)
        self.confirm_safe = QPushButton("现场已确认，恢复执行")
        self.confirm_safe.setToolTip("确认控制柜、夹爪和工位安全后恢复。清除草稿，等下一条新指令。")
        self.confirm_safe.hide()
        self.confirm_safe.clicked.connect(self.clear_hold)
        self.discard = QPushButton("取消本句")
        self.discard.setShortcut("Esc")
        self.discard.setToolTip("取消本句或倒计时（Esc），不会停止已在执行的动作")
        self.discard.clicked.connect(self.clear_phrase)
        self.level = QProgressBar()
        self.level.setTextVisible(False)
        self.level.setRange(0, 100)
        self.level.setFixedHeight(7)
        self.level.setMinimumWidth(35)
        self.level.setStyleSheet("QProgressBar{background:#33485b;border:none;border-radius:3px}"
                                 "QProgressBar::chunk{background:#65dfc0;border-radius:3px}")
        self.device = ui.label("CM564", "muted")
        row = QHBoxLayout()
        for widget in (self.listen, self.device, self.level, self.handsfree, self.discard):
            row.addWidget(widget)
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(38)
        box = self.input.parentWidget().layout()
        pos = box.indexOf(self.input)
        box.insertLayout(pos, row)
        box.insertWidget(pos + 1, self.note)
        box.insertWidget(pos + 2, self.confirm_safe)
        self.hint("勾选免按键执行即可连续收音，静音 2 秒后自动提交真机任务。请确保有人看护、急停可用。")
        self.input.textChanged.connect(self.edited)
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.tick)
        self.clock.setTimerType(Qt.PreciseTimer)
        self.clock.start(25)
        self.tick()

    def hint(self, message, warn=False):
        self.note.setStyleSheet("color:" + ("#ffcc83" if warn else "#83dac2") + ";font-size:13px")
        self.note.setText(message)

    def foreground(self):
        return self.isVisible() and self.isActiveWindow() and not self.isMinimized()

    def fresh(self):
        now = time.monotonic()
        return (self.ready and not self.stopping_service and now - self.health_at < 2.8
                and all(0 <= now - self.frames.get(k, {}).get("time", -10) < 2
                        for k in ("beam", "wrist")))

    def can_send(self):
        return (not self.safety_hold and not self.in_task and not self.exiting and not self.pending
                and bool(self.input.toPlainText().strip()) and super().can_send())

    def switch(self, on):
        self.listen.setText("关闭连续语音" if on else "开启连续语音")
        self.dictate.setVisible(not on)
        if on:
            self.begin()
        else:
            self.disarm()
            self.halt()
            self.hint("连续语音已关闭。麦克风已释放。")
        self.tick()

    def arm(self, checked):
        # The explicit click is the opt-in for this window. A fresh mute-only
        # process ignores any open-mic fragment until it first sees silence.
        if checked and not self.listen.isChecked():
            self.listen.setChecked(True)
            return
        self.drop_pending()
        self.resume_until = 0.
        self.halt()
        self.begin()

    def drop_pending(self):
        if self.pending:
            self.pending = None
            self.replace("")
            self.send.setEnabled(False)

    def disarm(self):
        self.handsfree.setChecked(False)
        self.resume_until = 0.
        self.drop_pending()

    def clear_hold(self):
        if (not self.safety_hold or self.in_task or self.exiting or
                not self.foreground() or not self.fresh()):
            return
        self.safety_hold = False
        self.confirm_safe.hide()
        self.clear_phrase()
        if not self.listen.isChecked():
            self.hint("现场已确认。请重新输入任务。")

    def replace(self, text):
        self.internal_edit = True
        try:
            self.input.setPlainText(text)
        finally:
            self.internal_edit = False

    def edited(self):
        if self.internal_edit or self.in_task or self.exiting:
            return
        if self.pending:
            self.pending = None
        if self.listen.isChecked():
            if self.input.toPlainText().strip():
                self.resume_until = 0.
                self.halt()
                self.hint("编辑中的文字不会自动提交。可手动执行，或取消本句再说。")
            else:
                self.begin()
        self.send.setEnabled(self.can_send())

    def clear_phrase(self):
        if self.in_task or self.exiting:
            return
        self.pending = None
        self.resume_until = 0.
        self.replace("")
        self.halt()
        self.begin()
        self.send.setEnabled(False)

    def begin(self):
        if (self.worker or self.in_task or self.exiting or self.resume_until
                or not self.listen.isChecked() or self.voice.state() != QProcess.NotRunning):
            return
        if self.input.toPlainText().strip():
            self.hint("已有文字，保留原文。执行或取消本句后开始收音。")
            return
        if self.handsfree.isChecked() and not (self.foreground() and self.fresh()):
            self.fault("等待窗口回到前台、模型和双相机就绪。")
            return
        self.hint("正在加载本地普通话识别…")
        self.meter_at = 0.
        self.started_at = time.monotonic()
        proc = self.worker = QProcess(self)
        proc.readyReadStandardOutput.connect(lambda: self.read_usb(proc))
        proc.finished.connect(lambda *_: self.ended(proc))
        proc.errorOccurred.connect(lambda error: self.ended(proc) if error == QProcess.FailedToStart else None)
        args = ["-EsBu", str(WORKER)]
        if self.handsfree.isChecked():
            args.append("--mute-only")
        proc.start(sys.executable, args)

    def halt(self):
        proc, self.worker = self.worker, None
        self.meter_at = 0.
        self.level.setValue(0)
        self.quiet = 0
        self.muted_at = None
        self.device.setText("CM564")
        if proc:
            proc.closeWriteChannel()
            if proc.state() != QProcess.NotRunning and not proc.waitForFinished(1300):
                proc.kill()
                proc.waitForFinished(500)
            proc.deleteLater()

    def ended(self, proc):
        if proc is self.worker:
            self.read_usb(proc)
        if proc is self.worker:
            self.fault("麦克风进程已退出，请检查 CM564。", retry=2.)

    def fault(self, message, *, retry=0.):
        """Suspend only the capture session, never carry audio or a task across it."""
        if self.exiting or self.in_task or not self.listen.isChecked():
            return
        self.drop_pending()
        self.halt()
        if self.input.toPlainText().strip():
            self.resume_until = 0.
            self.hint("草稿已保留，不会自动提交。取消本句后继续收音。", True)
            return
        # The timestamp is a retry floor, not a time limit on recovery.
        self.resume_until = time.monotonic() + retry
        self.hint(message + " 恢复后自动收音，请重新说。", True)

    def ready_hint(self):
        if self.safety_hold:
            self.hint("上轮状态未确认，当前仅听写。请现场检查夹爪和工位。", True)
        elif self.handsfree.isChecked():
            self.hint("请先静音，显示“已静音”后开麦说话。无需唤醒词。")
        else:
            self.hint("正在听 · 停顿约 1.3 秒或按静音完成听写。核对文字后点击执行任务。")

    def read_usb(self, proc):
        while proc is self.worker and proc.canReadLine():
            try:
                event = json.loads(bytes(proc.readLine()))
                if time.monotonic() - event["at"] > 1.5:
                    self.fault("语音响应过期，本句已丢弃。", retry=1.)
                    return
                self.on_audio(event)
            except (TypeError, ValueError, KeyError):
                self.fault("语音消息异常，本句已丢弃。", retry=2.)

    def on_audio(self, item):
        if self.in_task or self.exiting or self.resume_until or not self.listen.isChecked():
            return
        event = item["event"]
        if event == "fault":
            self.fault(item["text"], retry=2.)
        elif event == "level":
            self.meter_at = item["at"]
            self.quiet = self.quiet + 1 if item["rms"] < .0002 else 0
            self.device.setText("已静音" if item["muted"] else
                                "静音 / 无信号" if self.quiet >= 3 else "CM564")
            self.level.setValue(min(100, int(math.sqrt(item["rms"]) * 330)))
        elif event == "ready":
            self.ready_hint()
        elif event == "unmuted":
            self.muted_at = None
            if self.pending:
                self.pending = None
                self.replace("")
                self.send.setEnabled(False)
                self.hint("上一句已撤销 · 麦克风已打开，请说新指令。")
            else:
                self.hint("已开麦 · 可以自由说话，中途停顿不提交。说完请按静音。")
        elif event == "muted":
            self.muted_at = item["muted_at"]
            self.hint("已静音 · 请开麦说话。再次静音 2 秒后自动提交。"
                      if not self.safety_hold else "已静音 · 当前仅听写，待现场确认。", self.safety_hold)
        elif event == "speech":
            self.hint("正在听 · 说完请按静音，2 秒后执行。" if self.handsfree.isChecked() and not self.safety_hold
                      else "听到语音 · 说完停顿或静音即可")
        elif event == "decoding":
            self.hint("正在本机识别…")
        elif event == "text":
            self.received(item["text"].strip(), item.get("muted_at"))

    def received(self, text, muted_at=None):
        if (self.pending or self.in_task or self.exiting or self.resume_until
                or not self.worker or self.input.toPlainText().strip()):
            return
        auto = self.handsfree.isChecked()
        if not text:
            self.hint("未识别到语音，已静音。可重新开麦。" if auto else "未识别到语音，请重说。")
            return
        if self.safety_hold:
            self.replace(text)
            self.halt()
            self.send.setEnabled(False)
            self.hint("仅听写 · 上轮状态未确认。现场确认后将清空草稿，请重新说。", True)
            return
        if auto:
            if (muted_at is None or muted_at != self.muted_at or
                    not 0 <= time.monotonic() - muted_at < COUNTDOWN or
                    not self.foreground() or not self.fresh()):
                self.fault("未确认静音、识别过期或工位未就绪，本句未提交。")
                return
            self.replace(text)
            self.pending = (text, muted_at + COUNTDOWN)
            self.send.setEnabled(False)
            self.tick()
            return
        self.replace(text)
        self.halt()
        self.send.setEnabled(self.can_send())
        self.hint("仅听写 · 请核对后点击执行任务，或取消本句重说。")

    def tick(self):
        idle = not (self.in_task or self.exiting)
        self.listen.setEnabled(idle and self.voice.state() == QProcess.NotRunning)
        self.discard.setEnabled(idle and self.listen.isChecked())
        now = time.monotonic()
        self.handsfree.setEnabled(idle and self.voice.state() == QProcess.NotRunning)
        if self.safety_hold:
            self.confirm_safe.setEnabled(idle and self.foreground() and self.fresh())
        if not idle:
            return
        if self.worker and now - (self.meter_at or self.started_at) > (2 if self.meter_at else 12):
            self.fault("收音超时，本句已丢弃。", retry=2.)
            return
        if self.resume_until:
            if now >= self.resume_until and self.foreground() and (self.fresh() or not self.handsfree.isChecked()):
                self.resume_until = 0.
                self.begin()
            return
        if not self.handsfree.isChecked() or not self.worker:
            return
        if not self.foreground() or not self.fresh():
            self.fault("等待窗口前台、推理链路和双相机就绪。")
            return
        if not self.pending:
            return
        goal, deadline = self.pending
        if (goal != self.input.toPlainText() or not self.worker or self.muted_at is None
                or now - self.meter_at > .6):
            self.fault("收音中断或文字改变，取消待执行指令。")
            return
        if now < deadline:
            self.hint(f"{math.ceil((deadline-now)*10)/10:.1f} 秒后执行 · 再次开麦或按 Esc 撤销。", True)
            return
        if now - deadline > .5 or self.worker.state() != QProcess.Running:
            self.fault("本句已过期，未执行。")
            return
        self.pending = None
        if self.can_send():
            self.start_task(goal)
        else:
            self.replace("")
            self.fault("本句未提交，请重新检查现场。")

    def changeEvent(self, event):
        super().changeEvent(event)
        if (event.type() == QEvent.ActivationChange and hasattr(self, "handsfree")
                and self.handsfree.isChecked() and not self.foreground()):
            self.fault("窗口已离开前台，本句未提交。")

    def start_task(self, prompt):
        if not self.can_send():
            return
        self.in_task = True
        self.pending = None
        self.interrupted = self.next_voice_turn = False
        self.halt()
        self.rounds += 1
        self.input.setReadOnly(True)
        self.prompt_choice.setEnabled(False)
        self.tick()
        self.hint(f"第 {self.rounds} 条执行中 · 收音暂停，不排队。请用停止任务按钮中止。")
        super().start_task(prompt)

    def cancel_request(self):
        self.interrupted = True
        super().cancel_request()

    def task_finished(self, *status):
        if not self.in_task or self.task.state() != QProcess.NotRunning:
            return
        self.ready = False
        self.health_at = 0.
        super().task_finished(*status)
        normal = (len(status) == 2 and status == (0, QProcess.NormalExit)
                  and self.next_voice_turn and not self.interrupted)
        self.in_task = False
        self.input.setReadOnly(False)
        self.prompt_choice.setEnabled(True)
        if self.exiting or self.closing_after_task:
            return
        if not normal:
            self.safety_hold = True
            self.confirm_safe.show()
            self.confirm_safe.setEnabled(False)
            self.send.setEnabled(False)
            self.hint("上轮中止或未确认完成。请现场检查夹爪、控制柜及工作区，当前仅可听写。", True)
            if self.listen.isChecked():
                self.resume_until = time.monotonic()
        elif self.listen.isChecked():
            self.hint(f"第 {self.rounds} 条已结束 · 等待双相机和模型恢复…")
            self.resume_until = time.monotonic()
        else:
            self.hint(f"第 {self.rounds} 条已结束。可继续输入新任务。")
        self.check_health()

    def closeEvent(self, event):
        self.exiting = True
        self.clock.stop()
        self.disarm()
        self.halt()
        super().closeEvent(event)
