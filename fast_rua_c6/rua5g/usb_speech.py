"""CM564 -> PipeWire -> local Silero + SenseVoice. No robot or network client."""
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import voice

VAD_FILE = voice.DATA / "silero_vad.onnx"
VAD_SHA = "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"
RATE, WINDOW = 16000, 512
SILENCE = 1.3
MAX_SECONDS = 18
MUTE_RMS = 0.0002  # CM564 measured digital silence, not conversational quiet.
MUTE_FRAMES = 8    # 8 x 512 samples at 16 kHz = 256 ms.
MAX_OPEN_SECONDS = 45


def source():
    listing = subprocess.check_output(
        ["pactl", "--format=json", "list", "sources"], text=True, timeout=2)
    inputs = [s for s in json.loads(listing)
              if s["name"].startswith("alsa_input.usb-")
              and "UGREEN_CM564_USB_Audio" in s["name"]]
    if len(inputs) != 1:
        raise RuntimeError("未找到唯一的绿联 CM564 输入，请检查 USB。")
    mic = inputs[0]
    return mic["name"], str(mic["properties"]["object.serial"]), mic["mute"]


def output(event, **data):
    print(json.dumps(dict(event=event, at=time.monotonic(), **data),
                     ensure_ascii=False), flush=True)


class Segmenter:
    def __init__(self, emit=output):
        sys.path.insert(0, str(voice.RUNTIME))
        import numpy as np
        import sherpa_onnx as so
        self.np = np
        self.emit = emit
        if not VAD_FILE.exists() or hashlib.sha256(VAD_FILE.read_bytes()).hexdigest() != VAD_SHA:
            raise RuntimeError("缺少匹配的语音端点模型，请运行 rua5g/setup_vad.sh")
        config = so.VadModelConfig()
        config.silero_vad.model = str(VAD_FILE)
        config.silero_vad.min_silence_duration = SILENCE
        config.silero_vad.min_speech_duration = 0.20
        config.silero_vad.max_speech_duration = 30
        self.vad = so.VoiceActivityDetector(config, buffer_size_in_seconds=36)
        self.rec = so.OfflineRecognizer.from_sense_voice(
            model=str(voice.MODEL / "model.int8.onnx"), tokens=str(voice.MODEL / "tokens.txt"),
            num_threads=4, provider="cpu", language="zh", use_itn=True)
        self.talking = False
        self.frames = 0

    def decode(self, samples):
        stream = self.rec.create_stream()
        stream.accept_waveform(RATE, self.np.asarray(samples, dtype="float32"))
        self.rec.decode_stream(stream)
        return stream.result.text.strip()

    def feed(self, pcm, frame_at=None):
        x = self.np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768
        self.vad.accept_waveform(x)
        if self.vad.is_speech_detected() and not self.talking:
            self.emit("speech")
            self.talking = True
        if self.talking:
            self.frames += 1
            if self.frames * WINDOW > MAX_SECONDS * RATE:
                # Never execute a truncated first half or interpret its tail as another task.
                raise RuntimeError("单句过长，已丢弃。请分句说。")
        if not self.vad.empty():
            self.emit("decoding")
            samples = self.vad.front.samples
            self.vad.pop()
            text = self.decode(samples)
            self.talking = False
            self.frames = 0
            self.emit("text", text=" ".join(text.split()))
        return float(self.np.sqrt(self.np.mean(x * x)))


class MuteSegmenter(Segmenter):
    """Decode one complete open-microphone interval, including speech pauses.

    CM564's button can return digital silence without changing PulseAudio's
    mute flag. Before the first confirmed mute we deliberately ignore all
    speech: enabling a session mid-conversation must not submit a fragment.
    """
    def __init__(self, emit=output):
        super().__init__(emit)
        self.muted = None
        self.quiet = 0
        self.audio = []

    def feed(self, pcm, frame_at=None):
        x = self.np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768
        rms = float(self.np.sqrt(self.np.mean(x * x)))
        self.accept(x, rms, time.monotonic() if frame_at is None else frame_at)
        return rms

    def accept(self, x, rms, frame_at):
        if rms < MUTE_RMS:
            if self.muted is True:
                return
            if self.quiet == 0:
                self.muted_at = frame_at
            self.quiet += 1
        else:
            self.quiet = 0
            if self.muted is True:
                self.muted = False
                self.emit("unmuted")

        if self.muted is False:
            if (len(self.audio) + 1) * WINDOW > MAX_OPEN_SECONDS * RATE:
                self.audio.clear()
                raise RuntimeError("开麦时间过长，本句已丢弃。请先静音。")
            self.audio.append(x)
            if not self.talking:
                # VAD rejects empty/noise-only intervals. It never chooses
                # either boundary of the utterance in this mode.
                self.vad.accept_waveform(x)
                if self.vad.is_speech_detected():
                    self.talking = True
                    self.emit("speech")

        if self.quiet < MUTE_FRAMES:
            return
        self.muted = True
        self.emit("muted", muted_at=self.muted_at)
        if not self.audio:
            return  # Initial mute only arms the next opening.
        self.vad.reset()
        audio, self.audio = self.audio, []
        text = ""
        if self.talking:
            self.talking = False
            self.emit("decoding")
            text = self.decode(self.np.concatenate(audio))
        self.emit("text", text=text, muted_at=self.muted_at)


def main(mute_only=False):
    name, serial, muted = source()
    segmenter = MuteSegmenter() if mute_only else Segmenter()
    # Target this exact PipeWire node. Never migrate to the motherboard microphone.
    args = ["pw-record", "--target", serial, "--rate=16000", "--channels=1",
            "--format=s16", "--latency=40ms", "-P",
            "{ node.dont-reconnect = true node.dont-fallback = true node.dont-move = true }", "-"]
    with subprocess.Popen(args, stdout=subprocess.PIPE, bufsize=0) as cap:
        try:
            buf = bytearray()
            tick = check = 0
            level = 0.
            ready = False
            while True:
                available, _, _ = select.select([sys.stdin, cap.stdout], [], [], 2)
                if sys.stdin in available:
                    return  # Discard unfinished speech on pause, close or handover.
                if not available or not (data := os.read(cap.stdout.fileno(), 4096)):
                    raise RuntimeError("CM564 音频中断，请检查 USB。")
                now = time.monotonic()
                if now >= check:
                    current, instance, muted = source()
                    if (current, instance) != (name, serial):
                        raise RuntimeError("USB 输入已改变，等待 CM564。")
                    check = now + .6
                if not ready:
                    output("ready", muted=False if mute_only else muted)
                    ready = True
                # PipeWire applies system mute to the captured stream. Don't
                # blank the first syllable after unmuting using a stale UI flag.
                buf.extend(data)
                while len(buf) >= WINDOW * 2:
                    frame_at = now - len(buf) / (2 * RATE)
                    level = max(level, segmenter.feed(bytes(buf[:WINDOW * 2]), frame_at))
                    del buf[:WINDOW * 2]
                if now >= tick:
                    state = segmenter.muted is True if mute_only else muted
                    output("level", rms=round(level, 5), muted=state)
                    tick = now + .16
                    level = 0.
        finally:
            cap.terminate()


if __name__ == "__main__":
    try:
        if sys.argv[1:] not in ([], ["--mute-only"]):
            raise ValueError("未知的麦克风模式")
        main(mute_only=bool(sys.argv[1:]))
    except Exception as exc:
        output("fault", text=str(exc)[-200:])
        sys.exit(1)
