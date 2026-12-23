"""No robot, live sound, network or cameras. Run on UE with system Python -EsB."""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import start
import usb_speech as speech
from PyQt5.QtTest import QTest
from PyQt5.QtCore import QProcess
from PyQt5.QtWidgets import QMessageBox

BLUE = "把蓝色的物体放进盒子里。"
YELLOW = "黄色的那个，移到刚刚蓝色的旁边。"
ROOT = Path(__file__).resolve().parent
FIXTURES = os.environ.get("FIXTURES")


class VoiceTests(unittest.TestCase):
    def test_exact_source(self):
        m = dict(name="alsa_input.usb-BlueTrm_UGREEN_CM564_USB_Audio_01.mono",
                 properties={"object.serial":"718"}, mute=False)
        with patch.object(subprocess, "check_output", return_value=json.dumps([m])):
            self.assertEqual(speech.source(), (m["name"],"718",False))
        for invalid in ([m,m], [], [dict(m,name="alsa_input.pci-internal")],
                        [dict(m,name="alsa_output.usb-UGREEN_CM564_USB_Audio.monitor")]):
            with patch.object(subprocess, "check_output", return_value=json.dumps(invalid)):
                with self.assertRaises(RuntimeError):
                    speech.source()

    def test_release_gate(self):
        # Execute the exact production predicate without importing camera / hardware deps.
        module = ast.parse((ROOT.parent/"general_task.py").read_text())
        fn = next(x for x in module.body if getattr(x, "name", "") == "next_voice_turn")
        world = dict(stop=SimpleNamespace(is_set=lambda: False))
        exec(compile(ast.Module([fn], type_ignores=[]), "<gate>", "exec"), world)
        gate = world["next_voice_turn"]
        state = dict(failed=False, live={"holding":False}, placed_and_retreated=True,
                     pick_at=None, last_released="block", unconfirmed_placement=None)
        self.assertTrue(gate(SimpleNamespace(**state), "done"))
        self.assertTrue(gate(SimpleNamespace(**(state|dict(last_released=None,placed_and_retreated=False))),"done"))
        for override in [dict(failed=True), dict(live={"holding":True}), dict(live={}),
                         dict(last_released=None,pick_at=(0,0,0)), dict(placed_and_retreated=False),
                         dict(unconfirmed_placement="weak")]:
            self.assertFalse(gate(SimpleNamespace(**(state|override)), "done"))
        for status in ("keep_partial","stuck",None):
            self.assertFalse(gate(SimpleNamespace(**state), status))
        world["stop"].is_set=lambda:True
        self.assertFalse(gate(SimpleNamespace(**state),"done"))

    @unittest.skipUnless(FIXTURES, "Optional local Mandarin TTS fixtures")
    def test_real_asr(self):
        events = []
        seg = speech.Segmenter(lambda e,**v:events.append((e,v)))
        def feed(data):
            n = speech.WINDOW*2
            for i in range(0,len(data),n):
                seg.feed(data[i:i+n].ljust(n,b'\0'))
        feed(bytes(64000))
        self.assertFalse(events)
        for i in range(1,7):
            with wave.open(str(Path(FIXTURES)/f"test{i}.wav")) as wav:
                feed(wav.readframes(wav.getnframes()))
            feed(bytes(64000))
        lines=[v["text"] for e,v in events if e=="text"]
        print('Local ASR', lines)
        self.assertEqual(len(lines),6)
        self.assertIn("蓝色", lines[2])
        self.assertIn("取消", lines[3])
        self.assertIn("不要", lines[5])

class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        start.configure()
        cls.app = start.ui.QApplication.instance() or start.ui.QApplication([])

    def setUp(self):
        self.calls = []
        self.worker_args = []
        self.ok = True
        # Guard the entire run, including recovery and the in-window unlock.
        dialog = patch.object(QMessageBox, "question", return_value=QMessageBox.No)
        self.question = dialog.start()
        self.addCleanup(dialog.stop)
        safe = patch.object(start.FiveGConsole,"start_cameras")
        safe.start()
        self.addCleanup(safe.stop)
        self.w = w = start.FiveGConsole()
        w.show()
        self.app.processEvents()
        w.health_timer.stop()
        w.frame_timer.stop()
        w.clock.stop()
        w.key = "offline-test-key"
        w.check_health = lambda: None
        orig = QProcess.start
        def fake_start(proc, prog, args):
            if proc is w.task:
                self.calls.append(w.chat.toPlainText().splitlines()[-1])
                stub = ("import sys,json,time; prompt=sys.stdin.readline().strip();"
                        "time.sleep(.1); print(json.dumps(dict(event='done',text=prompt,"
                        f"next_voice_turn={self.ok!r})),flush=True)")
            elif proc is w.worker:
                self.worker_args.append(tuple(args))
                stub = ("import sys,time,json; print(json.dumps(dict(event='ready',"
                        "at=time.monotonic())),flush=True);sys.stdin.read()")
            else:
                raise AssertionError("Unexpected process")
            orig(proc,sys.executable,["-EsBu","-c",stub])
        patcher=patch.object(QProcess,"start",fake_start)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.live()
        w.listen.click()
        self.wait_ready()

    def tearDown(self):
        self.w.close()
        QTest.qWait(30)
        self.question.assert_not_called()

    def live(self):
        w=self.w
        w.health_at=w.meter_at=time.monotonic()
        w.frames={k:{"time":w.health_at} for k in ("beam","wrist")}
        w.ready=True
        w.tick()

    def wait_ready(self):
        w=self.w
        self.assertTrue(w.worker)
        self.assertTrue(w.worker.waitForStarted(2000))
        QTest.qWait(55)
        self.live()
        self.assertTrue(w.foreground())
        self.assertTrue(w.handsfree.isEnabled())

    def arm(self):
        self.w.handsfree.click()
        self.question.assert_not_called()
        self.wait_ready()
        self.assertIn("--mute-only", self.worker_args[-1])
        self.assert_selected()

    def assert_selected(self):
        self.assertTrue(self.w.listen.isChecked())
        self.assertTrue(self.w.handsfree.isChecked())

    def resume(self):
        w = self.w
        self.assert_selected()
        self.assertIsNone(w.pending)
        self.assertEqual(w.input.toPlainText(), "")
        if w.worker is None:
            self.assertTrue(w.resume_until, w.note.text())
            w.resume_until = time.monotonic() - .1
        self.live()
        self.wait_ready()
        self.assert_selected()
        self.assertIn("--mute-only", self.worker_args[-1])
        self.assertIsNone(w.pending)
        self.assertIsNone(w.muted_at)

    def speak(self, phrase):
        w=self.w
        stamp=time.monotonic()-.35
        w.on_audio(dict(event="unmuted"))
        w.on_audio(dict(event="speech"))
        self.assertIsNone(w.pending)
        w.on_audio(dict(event="muted",muted_at=stamp))
        w.on_audio(dict(event="text",text=phrase,muted_at=stamp))
        return stamp

    def mute_phrase(self, phrase):
        w=self.w
        stamp=self.speak(phrase)
        self.assertEqual(w.pending,(phrase,stamp+2.0))
        self.assertEqual(w.input.toPlainText(),phrase)

    def submit(self, phrase=BLUE, *, stop=False):
        w=self.w
        self.mute_phrase(phrase)
        self.assertTrue(w.pending)
        self.assertFalse(w.send.isEnabled())
        w.pending=(w.pending[0],time.monotonic()-.01)
        w.tick()
        self.assertTrue(w.in_task)
        self.assertIsNone(w.worker)
        self.assertFalse(w.listen.isEnabled())
        if stop:
            w.cancel_request()
        w.on_audio(dict(event="text",text=YELLOW))
        self.assertEqual(w.input.toPlainText(),"")
        self.assertTrue(w.task.waitForFinished(2000))
        self.app.processEvents()
        self.assertFalse(w.in_task)

    def test_one_click_handsfree(self):
        w = self.w
        w.listen.click()
        self.assertFalse(w.listen.isChecked())
        self.assertFalse(w.handsfree.isChecked())
        w.handsfree.click()
        self.wait_ready()
        self.assert_selected()
        self.assertIn("--mute-only", self.worker_args[-1])
        self.assertFalse(self.calls)
        self.submit(YELLOW)
        self.resume()
        self.assertEqual(self.calls,[YELLOW])

    def test_two_turns(self):
        self.arm()
        for seq,phrase in enumerate((BLUE,YELLOW),1):
            self.submit(phrase)
            self.resume()
            self.assertEqual(self.w.rounds,seq)
            self.assertFalse(self.w.pending)
        self.assertEqual(self.calls,[BLUE,YELLOW])

    def test_verbatim_free_text(self):
        self.arm()
        for phrase in ("物体往左边挪一点。", "请说一说桌上有些什么。", "机械臂，观察。", "不要移动。", "取消。"):
            self.mute_phrase(phrase)
            self.w.on_audio(dict(event="unmuted"))
            self.assertEqual(self.w.input.toPlainText(),"")
        self.assertFalse(self.calls)

    def test_stale_or_missing_mute(self):
        self.arm()
        self.w.received(BLUE)
        self.resume()
        expired = time.monotonic() - 4
        self.w.on_audio(dict(event="muted", muted_at=expired))
        self.w.received(BLUE, expired)
        self.resume()
        self.assertFalse(self.calls)

    def test_draft(self):
        w=self.w
        w.received(BLUE)
        self.assertEqual(w.input.toPlainText(),BLUE)
        self.assertFalse(w.pending)
        self.assertIsNone(w.worker)
        self.assertTrue(w.send.isEnabled())
        w.discard.click()
        self.wait_ready()
        self.assertFalse(w.input.toPlainText())
        self.assertFalse(self.calls)

    def test_lost_link(self):
        self.arm()
        self.mute_phrase(BLUE)
        w=self.w
        w.ready=False
        w.tick()
        self.assert_selected()
        self.assertIsNone(w.pending)
        self.assertIsNone(w.worker)
        w.resume_until=time.monotonic()-20
        w.tick()
        self.assertIsNone(w.worker)
        self.resume()
        self.assertFalse(self.calls)
        self.submit(YELLOW)
        self.assertEqual(self.calls,[YELLOW])

    def test_stale_camera(self):
        self.arm()
        self.mute_phrase(BLUE)
        self.w.frames.clear()
        self.w.tick()
        self.assertIsNone(self.w.worker)
        self.resume()
        self.assertFalse(self.calls)

    def test_lost_focus_then_return(self):
        self.arm()
        self.mute_phrase(BLUE)
        w=self.w
        with patch.object(w, "foreground", return_value=False):
            w.tick()
            self.assert_selected()
            self.assertIsNone(w.worker)
            self.assertIsNone(w.pending)
            w.resume_until=time.monotonic()-.1
            self.live()
            self.assertIsNone(w.worker)
        self.resume()
        self.assertFalse(self.calls)

    def test_listener_disabled_during_retry(self):
        self.arm()
        self.mute_phrase(BLUE)
        w=self.w
        w.ready=False
        w.tick()
        self.assert_selected()
        w.listen.click()
        self.assertFalse(w.listen.isChecked())
        self.assertFalse(w.resume_until)
        self.live()
        self.assertIsNone(w.worker)
        self.assertIsNone(w.pending)
        self.assertEqual(w.input.toPlainText(),"")
        self.assertFalse(self.calls)

    def test_interrupt(self):
        self.arm()
        w=self.w
        self.mute_phrase(BLUE)
        w.on_audio(dict(event="unmuted"))
        self.assertTrue(w.worker)
        self.assertFalse(w.pending)
        self.mute_phrase(BLUE)
        w.input.setPlainText("改成别的任务")
        self.assertFalse(w.pending)
        self.assert_selected()
        self.live()
        self.assertEqual(w.input.toPlainText(),"改成别的任务")
        self.assertIsNone(w.worker)
        w.discard.click()
        self.resume()
        self.assertFalse(self.calls)

    def test_release_not_proven(self):
        self.arm()
        self.ok=False
        self.submit()
        w=self.w
        self.assertTrue(w.safety_hold)
        self.resume()
        self.assertTrue(w.safety_hold)
        self.assertTrue(w.confirm_safe.isVisible())
        self.speak(YELLOW)
        self.live()
        self.assertEqual(w.input.toPlainText(),YELLOW)
        self.assertIsNone(w.pending)
        self.assertTrue(w.safety_hold)
        self.assertEqual(self.calls,[BLUE])
        w.confirm_safe.click()
        self.assertFalse(w.safety_hold)
        self.resume()
        self.assertEqual(self.calls,[BLUE])
        self.ok=True
        self.submit("请把黄色的物体放进盒子里。")
        self.assertEqual(self.calls,[BLUE,"请把黄色的物体放进盒子里。"])

    def test_stop_beats_late_success(self):
        # The synthetic task still reports success after the stop signal.
        self.arm()
        self.submit(stop=True)
        self.assertTrue(self.w.safety_hold)
        self.resume()
        self.speak(YELLOW)
        self.live()
        self.assertTrue(self.w.safety_hold)
        self.assertIsNone(self.w.pending)
        self.assertEqual(self.calls,[BLUE])

    def test_unplug(self):
        self.arm()
        self.mute_phrase(BLUE)
        self.w.on_audio(dict(event="fault",text="USB 断开"))
        self.assertIsNone(self.w.worker)
        self.assert_selected()
        self.assertIsNone(self.w.pending)
        self.resume()
        self.assertFalse(self.calls)

    def test_meter_timeout(self):
        self.arm()
        self.mute_phrase(BLUE)
        self.w.meter_at=time.monotonic()-5
        self.w.tick()
        self.assertIsNone(self.w.worker)
        self.resume()
        self.assertFalse(self.calls)

    def test_noncommand_and_timeout(self):
        self.arm()
        w=self.w
        w.received("",time.monotonic())
        self.assertFalse(w.pending)
        self.assertTrue(w.worker)
        self.mute_phrase(YELLOW)
        w.pending=(w.pending[0],time.monotonic()-3)
        w.tick()
        self.assertFalse(w.pending)
        self.resume()
        self.assertFalse(self.calls)


if __name__=="__main__":
    unittest.main()
