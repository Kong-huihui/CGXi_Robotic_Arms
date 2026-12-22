"""Offline Mandarin dictation worker. Closing stdin ends the utterance."""
import os
from pathlib import Path
import select
import subprocess
import sys
import time

DATA = Path(__file__).resolve().parents[1] / ".isaacsim-local/voice"


MODEL = DATA / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
RUNTIME = DATA / "runtime"


def microphone():
    def pactl(*args):
        return subprocess.check_output(["pactl", *args], text=True, timeout=3).strip()

    sources = [line.split()[1] for line in pactl("list", "short", "sources").splitlines()
               if not line.split()[1].endswith(".monitor")]
    if not sources:
        raise RuntimeError("未找到麦克风，请检查系统声音输入设置")
    preferred = pactl("get-default-source")
    return preferred if preferred in sources else sources[0]


def record():
    command = ["parec", "--device=" + microphone(), "--raw", "--format=s16le",
               "--rate=16000", "--channels=1", "--latency-msec=50"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as mic:
        try:
            audio = bytearray()
            end = time.monotonic() + 30
            while time.monotonic() < end:
                ready, _, _ = select.select([mic.stdout, sys.stdin], [], [], 2)
                if sys.stdin in ready:
                    break
                if not ready or not (chunk := os.read(mic.stdout.fileno(), 8192)):
                    raise RuntimeError("无法读取麦克风，请检查声音输入设备")
                if not audio:
                    print("recording", flush=True)
                audio.extend(chunk)
            return bytes(audio)
        finally:
            mic.kill()


def transcribe(audio):
    import numpy as np
    import sherpa_onnx

    samples = np.frombuffer(audio, dtype="<i2").astype(np.float32) / 32768
    if len(samples) < 3200 or not samples.any():
        return ""
    recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(MODEL / "model.int8.onnx"), tokens=str(MODEL / "tokens.txt"),
        num_threads=4, provider="cpu", language="zh", use_itn=True,
    )
    stream = recognizer.create_stream()
    stream.accept_waveform(16000, samples)
    recognizer.decode_stream(stream)
    return " ".join(stream.result.text.split())


if __name__ == "__main__":
    try:
        sys.path.insert(0, str(RUNTIME))
        if not all(path.exists() for path in (RUNTIME / "sherpa_onnx", RUNTIME / "numpy",
                                              MODEL / "model.int8.onnx", MODEL / "tokens.txt")):
            raise RuntimeError("请先运行 bash fast_rua_c6/setup_voice.sh")
        pcm = record()
        print("processing", flush=True)
        print(transcribe(pcm))
    except (ImportError, RuntimeError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
