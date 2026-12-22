"""Run with /usr/bin/python3 -B -m unittest test_voice from fast_rua_c6."""
import os
import sys
import wave
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from console import QApplication, Console, QProcess
import voice


class VoiceTest(unittest.TestCase):
    @unittest.skipUnless((voice.MODEL / "test_wavs/zh.wav").exists(), "请先安装语音模型")
    def test_sense_voice(self):
        with patch.object(sys, "path", [str(voice.RUNTIME), *sys.path]):
            with wave.open(str(voice.MODEL / "test_wavs/zh.wav")) as sample:
                text = voice.transcribe(sample.readframes(sample.getnframes()))
            self.assertIn("早上9点至下午5点", text)
            self.assertEqual(voice.transcribe(bytes(32000)), "")

    def test_source(self):
        with patch("voice.subprocess.check_output", side_effect=[
                "1 output.monitor\n2 microphone", "output.monitor"]):
            self.assertEqual(voice.microphone(), "microphone")
        with patch("voice.subprocess.check_output", return_value="1 output.monitor"):
            with self.assertRaises(RuntimeError):
                voice.microphone()

    def test_prompt(self):
        app = QApplication.instance() or QApplication([])
        with patch.object(Console, "start_cameras"):
            window = Console()
            app.processEvents()
        window.ready = True
        window.input.setPlainText("请")
        start = window.voice.start
        def fake_worker(program, args):
            start(program, ["-c", "import sys; print('recording',flush=True); "
                            "sys.stdin.read(); print('processing'); print('拿起红色方块')"])
        with patch.object(window.voice, "start", fake_worker):
            window.dictate.click()
            self.assertTrue(window.voice.waitForReadyRead(3000))
            self.assertFalse(window.can_send())
            window.dictate.click()
            self.assertTrue(window.voice.waitForFinished(3000))
        self.assertEqual(window.input.toPlainText(), "请拿起红色方块")
        self.assertEqual(window.task.state(), QProcess.NotRunning)
        self.assertTrue(window.send.isEnabled())
        window.voice.start("/usr/bin/python3", ["-c", "import sys; sys.exit('录音失败')"])
        self.assertTrue(window.voice.waitForFinished(3000))
        self.assertIn("录音失败", window.chat.toPlainText())
        self.assertTrue(window.dictate.isEnabled())
        self.assertEqual(window.input.toPlainText(), "请拿起红色方块")
