"""Local RGB preview. The pipe carries JPEG frames; no image files are written."""
import base64
import json
from io import BytesIO
from threading import Event, Lock, Thread
import sys
import time

import pyrealsense2 as rs
import numpy as np
from PIL import Image

CAMERAS = {"beam": "BEAM_CAMERA_SERIAL", "wrist": "WRIST_CAMERA_SERIAL"}
stop = Event()
output = Lock()


def emit(message):
    with output:
        print(json.dumps(message, ensure_ascii=False), flush=True)


def capture(name, serial):
    pipeline = rs.pipeline()
    config = rs.config()
    config.enable_device(serial)
    config.enable_stream(rs.stream.color, 848, 480, rs.format.rgb8, 30)
    started = False
    try:
        pipeline.start(config)
        started = True
        count = 0
        while not stop.is_set():
            frame = pipeline.wait_for_frames(2200).get_color_frame()
            count += 1
            if not frame or count < 20 or count % 5:
                continue
            data = np.asanyarray(frame.get_data())
            with BytesIO() as buffer:
                Image.fromarray(data).save(buffer, format="JPEG", quality=90)
                emit({"camera": name, "jpeg": base64.b64encode(buffer.getvalue()).decode("ascii"),
                      "time": time.monotonic()})
    except Exception as error:
        emit({"camera": name, "error": str(error)})
    finally:
        if started:
            pipeline.stop()


if __name__ == "__main__":
    workers = [Thread(target=capture, args=item, daemon=True) for item in CAMERAS.items()]
    for worker in workers:
        worker.start()
    try:
        # EOF means the console has closed.
        sys.stdin.buffer.read()
    finally:
        stop.set()
        for worker in workers:
            worker.join(timeout=3)
