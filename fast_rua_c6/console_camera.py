"""Local RGB preview. The pipe carries JPEG frames; no image files are written."""
import base64
import json
from io import BytesIO
from threading import Event, Lock, Thread
import sys
import time

import numpy as np
from PIL import Image
from rs_stream import camera_error, open_stream

CAMERAS = {"beam": "262422302578", "wrist": "262422303690"}
stop = Event()
output = Lock()


def emit(message):
    with output:
        print(json.dumps(message, ensure_ascii=False), flush=True)


def capture(name, serial):
    def retry(attempt, error):
        emit({"camera": name, "error": f"{camera_error(name,serial,error)}。启动重连 {attempt}/2"})

    pipeline = None
    try:
        pipeline = open_stream(serial, False, stop, retry)
        if pipeline is None:
            return
        count = 19
        while not stop.is_set():
            frame = pipeline.wait_for_frames(2200).get_color_frame()
            count += 1
            if not frame or count % 5:
                continue
            data = np.asanyarray(frame.get_data())
            with BytesIO() as buffer:
                Image.fromarray(data).save(buffer, format="JPEG", quality=90)
                emit({"camera": name, "jpeg": base64.b64encode(buffer.getvalue()).decode("ascii"),
                      "time": time.monotonic()})
    except Exception as error:
        emit({"camera": name, "error": camera_error(name,serial,error)})
    finally:
        if pipeline is not None:
            try:
                pipeline.stop()
            except RuntimeError as error:
                emit({"camera": name, "error": camera_error(name,serial,error)})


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
