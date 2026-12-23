"""No device access. Optional FIXTURES exercises real local VAD and dictation."""
from array import array
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
import wave

import usb_speech as mic


class TestMuteEdge(unittest.TestCase):
    def setUp(self):
        self.events = []
        with patch.object(mic.Segmenter, "__init__", return_value=None):
            self.s = mic.MuteSegmenter()
        self.s.emit = lambda event, **kw: self.events.append((event, kw))
        self.s.talking = False
        self.s.vad = Mock()
        self.s.vad.is_speech_detected.return_value = True
        self.s.np = Mock()
        self.s.np.concatenate.side_effect = tuple
        self.s.decode = Mock(return_value="把红色物体放到左边。")
        self.now = 125.

    def feed(self, count, rms=0):
        for _ in range(count):
            self.s.accept(self.now, rms, self.now)
            self.now += mic.WINDOW / mic.RATE

    def names(self):
        return [name for name, _ in self.events]

    def test_wait_for_initial_mute(self):
        self.feed(90, .021)
        self.assertFalse(self.s.audio)
        self.feed(mic.MUTE_FRAMES - 1)
        self.assertEqual(self.events, [])
        self.feed(1)
        self.feed(300)
        self.assertEqual(self.names(), ["muted"])
        self.s.decode.assert_not_called()

    def test_pause_preserves_exact_utterance(self):
        self.feed(mic.MUTE_FRAMES)
        start = self.now
        self.feed(28, .021)
        self.feed(100, .003)  # 3.2 s open-mic pause
        self.feed(5)  # short packet of zeros
        self.feed(20, .026)
        self.assertEqual(self.names(), ["muted", "unmuted", "speech"])
        stamp = self.now
        self.feed(mic.MUTE_FRAMES)
        self.feed(35)
        self.assertEqual(self.names(), ["muted", "unmuted", "speech", "muted", "decoding", "text"])
        self.assertEqual(self.events[-1][1], dict(text="把红色物体放到左边。", muted_at=stamp))
        audio = self.s.decode.call_args.args[0]
        self.assertEqual(audio[0], start)
        self.assertEqual(len(audio), 28+100+5+20+mic.MUTE_FRAMES)
        self.assertFalse(self.s.audio)

    def test_reopen_and_noise_only(self):
        self.feed(mic.MUTE_FRAMES)
        self.feed(15, .012)
        self.feed(mic.MUTE_FRAMES)
        self.s.vad.is_speech_detected.return_value = False
        self.feed(1, .003)
        self.assertEqual(self.names()[-1], "unmuted")
        self.assertFalse(self.s.muted)
        self.feed(25, .003)
        self.feed(mic.MUTE_FRAMES)
        self.assertEqual(self.events[-1][1]["text"], "")
        self.assertEqual(self.s.decode.call_count, 1)
        self.assertEqual(self.s.vad.reset.call_count, 2)

    def test_never_decode_overflow(self):
        self.feed(mic.MUTE_FRAMES)
        with self.assertRaises(RuntimeError):
            self.feed(mic.MAX_OPEN_SECONDS * mic.RATE // mic.WINDOW + 1, .018)
        self.assertFalse(self.s.audio)
        self.s.decode.assert_not_called()

    @unittest.skipUnless(os.environ.get("FIXTURES"), "optional Mandarin WAVs")
    def test_sensevoice_no_wakeword(self):
        seg = mic.MuteSegmenter(self.s.emit)
        zero = bytes(mic.WINDOW * 2)
        for _ in range(mic.MUTE_FRAMES):
            seg.feed(zero)
        for i in (3, 4):
            with wave.open(str(Path(os.environ["FIXTURES"]) / f"test{i}.wav")) as wav:
                while pcm := wav.readframes(mic.WINDOW):
                    # TTS recordings contain exact zeros. Simulate the measured
                    # open microphone noise floor in those frames.
                    values = array("h", pcm.ljust(len(zero), b"\0"))
                    if max(map(abs, values)) < 80:
                        values = array("h", [50,-50] * (mic.WINDOW // 2))
                    seg.feed(values.tobytes())
            for _ in range(mic.MUTE_FRAMES):
                seg.feed(zero)
        texts = [kw["text"] for name, kw in self.events if name == "text"]
        self.assertEqual(len(texts), 2)
        self.assertIn("蓝色", texts[0])
        self.assertIn("取消", texts[1])


if __name__ == "__main__":
    unittest.main()
