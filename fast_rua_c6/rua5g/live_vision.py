"""One paired D455 RGB observation through the 5G gateway. No robot interface."""
import argparse
import base64
from contextlib import closing
import json
import os
from pathlib import Path
from queue import Empty, Queue
import signal
import sys
import tempfile
from threading import Event, Thread
import time

import numpy as np
from PIL import Image
from console_camera import CAMERAS
from harness_sim import DFlashClient
from rs_stream import open_stream
from transport import LOCAL_PORT, MODEL


RUNS = Path(__file__).resolve().parent / "runs"
PROMPT = ("仅依据横梁、腕部两张当前 RGB 照片，逐项报告蓝色物体的位置和外观、"
          "灰盒的位置和盒内是否有物体、夹爪是否可见及看起来是否夹着物体。"
          "描述相对画面位置即可。没有机器人状态或深度，遮挡或不明确时请说无法确认，"
          "不要推断坐标、关节位置或传感器读数。仅用 finish 返回中文观察结论。")
FINISH = {
    "type": "function", "function": {
        "name": "finish", "description": "Report only what is visible in the images.",
        "parameters": {"type": "object", "properties": {
            "status": {"type": "string", "enum": ["done", "uncertain"]},
            "summary": {"type": "string", "description": "蓝色物体、灰盒及夹爪的可见情况"},
        }, "required": ["status", "summary"], "additionalProperties": False},
    },
}


def emit(**event):
    print(json.dumps(event, ensure_ascii=False), flush=True)


def capture_pair(cancel):
    """Use the preview's serials and SDK warmup. Times are host receive times."""
    frames = Queue()
    stop = Event()

    def capture(name, serial):
        def retry(n, error):
            emit(event="camera_retry", camera=name, attempt=n, reason=str(error))

        try:
            pipeline = open_stream(serial, False, stop, retry)
            if pipeline is None:
                return
            try:
                while not stop.is_set():
                    color = pipeline.wait_for_frames(2200).get_color_frame()
                    received = time.monotonic()
                    if color:
                        frames.put((name, received, np.asanyarray(color.get_data()).copy()))
            finally:
                pipeline.stop()
        except Exception as exc:
            frames.put((name, None, exc))

    workers = [Thread(target=capture, args=(name, CAMERAS[name]), daemon=True)
               for name in ("beam", "wrist")]
    latest = {}
    deadline = time.monotonic() + 25
    for worker in workers:
        worker.start()
    try:
        while time.monotonic() < deadline and not cancel.is_set():
            try:
                name, stamp, rgb = frames.get(timeout=.1)
            except Empty:
                continue
            if stamp is None:
                raise RuntimeError(f"{name} 相机异常，{rgb}")
            if rgb.shape != (480, 848, 3) or rgb.dtype != np.uint8:
                raise ValueError(f"{name} RGB 帧格式异常")
            latest[name] = (stamp, rgb)
            if len(latest) == 2:
                times = [f[0] for f in latest.values()]
                if max(times) - min(times) <= .100 and time.monotonic() - min(times) < .250:
                    return latest
        raise RuntimeError("观察已取消" if cancel.is_set() else "双相机未及时返回新鲜帧对")
    finally:
        stop.set()
        for worker in workers:
            worker.join(timeout=3)
        if any(w.is_alive() for w in workers):
            raise RuntimeError("相机采集未正常退出")


def parse_report(reply):
    if reply.finish_reason == "length" or len(reply.calls) != 1:
        raise ValueError("模型未返回一条完整的观察报告")
    call = reply.calls[0]["function"]
    if call["name"] != "finish":
        raise ValueError("已拒绝非 finish 调用")
    report = json.loads(call["arguments"])
    if (not isinstance(report, dict) or set(report) != {"status", "summary"}
            or report["status"] not in ("done", "uncertain")
            or not isinstance(report["summary"], str) or not report["summary"].strip()):
        raise ValueError("观察结果格式不符")
    return report


def observe(folder, result, cancel):
    if (os.environ.get("RUA_PORT") != "18728" or LOCAL_PORT != 18728
            or not os.environ.get("VLLM_API_KEY")):
        raise RuntimeError("本次 5G 端口或会话凭据未就绪")
    content = [{"type": "text", "text": PROMPT}]
    with closing(DFlashClient(LOCAL_PORT, model=MODEL)) as client:
        client.retries = 0
        pair = capture_pair(cancel)
        stats = result["frames"] = {}
        for name, label in (("beam", "over_shoulder"), ("wrist", "wrist")):
            stamp, rgb = pair[name]
            jpeg = folder / (name + ".jpg")
            Image.fromarray(rgb).save(jpeg, format="JPEG", quality=90)
            raw = jpeg.read_bytes()
            stats[name] = dict(received_monotonic=stamp, mean_rgb=round(float(rgb.mean()), 2),
                               jpeg_bytes=len(raw), file=jpeg.name)
            url = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
            content.extend([{"type": "text", "text": label},
                            {"type": "image_url", "image_url": {"url": url}}])
        now = time.monotonic()
        ages = [now - f[0] for f in pair.values()]
        result.update(oldest_ms=round(max(ages)*1000, 2),
                      skew_ms=round((max(ages) - min(ages))*1000, 2))
        emit(event="frames", **result)
        if min(ages) < 0 or max(ages) >= 2 or max(ages)-min(ages) > .100:
            raise RuntimeError("照片已过期或接收时间差过大，未上传")
        if not all(30 <= f["mean_rgb"] <= 225 for f in stats.values()):
            raise RuntimeError("双图亮度检查未通过，已保留照片，未上传")
        if cancel.is_set():
            raise InterruptedError("观察已取消")
        messages = [{"role": "system", "content": "You inspect images only. Call finish exactly once. No actions or code."},
                    {"role": "user", "content": content}]
        reply = client.ask(messages, [FINISH], deadline=now+75, stop=cancel.is_set)
        result.update(seconds=round(reply.seconds, 3), attempts=reply.attempts,
                      tool="finish", report=parse_report(reply))


def monitor(cancel):
    with os.fdopen(sys.stdin.fileno(), "rb", buffering=0, closefd=False) as stream:
        while not cancel.is_set():
            line = stream.readline(128)
            if not line or line.strip().upper() == b"STOP":
                cancel.set()
                return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--supervised", action="store_true", help="Cancel on STOP or stdin EOF")
    args = parser.parse_args()
    cancel = Event()
    for sig in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGHUP", signal.SIGTERM)):
        signal.signal(sig, lambda *_: cancel.set())
    if args.supervised:
        Thread(target=monitor, args=(cancel,), daemon=True).start()
    os.umask(0o077)
    RUNS.mkdir(mode=0o700, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="vision-", dir=RUNS))
    result = dict(folder=str(folder), model=MODEL, visual_only=True, executed=False)
    emit(event="start", **result)
    try:
        observe(folder, result, cancel)
    except Exception as exc:
        result["error"] = str(exc).replace(os.environ.get("VLLM_API_KEY") or "\x00", "[redacted]")
    (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    emit(event="error" if "error" in result else "done", **result)
    return int("error" in result)


if __name__ == "__main__":
    raise SystemExit(main())
