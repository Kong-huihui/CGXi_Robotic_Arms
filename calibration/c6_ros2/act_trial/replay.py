"""Replay recorded RGB and robot state with native ACT temporal ensembling. No device or SDK."""
import json
import socket
import sys
import time
from pathlib import Path

import cv2
import numpy as np

import rgb_act as policy
from temporal import CHUNK, Endpoint


def main(episode):
    if any(name != "lo" for _, name in socket.if_nameindex()):
        raise RuntimeError("Replay requires network isolation")
    policy.load_model()
    job = policy.job
    with np.load(episode / "aligned.npz", allow_pickle=False) as data:
        state = data["state"]
        frames = {k: data[k + "_index"] for k in ("beam", "right_wrist")}
    video = {k: cv2.VideoCapture(str(episode / "raw" / (k+".mp4"))) for k in frames}
    last = {k: -1 for k in video}
    plan = Endpoint()
    total = 0
    try:
        with (job / "predictions.jsonl").open("x", buffering=1) as stream:
            start = time.monotonic()
            for i in range(len(state)):
                if i == plan.stop:
                    break
                while time.monotonic() < start + i / 20:
                    if (job / "stop.request").exists():
                        return
                    time.sleep(min(.04, max(0., start + i / 20 - time.monotonic())))
                if (job / "stop.request").exists():
                    return
                batch = {}
                for k, cap in video.items():
                    idx = int(frames[k][i])
                    if idx <= last[k]:
                        raise ValueError("non-advancing camera index")
                    while last[k] < idx:
                        if not cap.grab():
                            raise ValueError("missing video frame")
                        last[k] += 1
                    ok, bgr = cap.retrieve()
                    if not ok:
                        raise ValueError("invalid video frame")
                    batch["observation.images."+k] = policy.tensor(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
                before = time.monotonic()
                result = policy.infer(state[i].tolist(), batch)
                elapsed = (time.monotonic()-before)*1000
                plan.observe(i, result["remaining"])
                print(json.dumps(dict(index=i, frames=last, time=time.time(), latency_ms=elapsed,
                                      **result), allow_nan=False), file=stream)
                total += 1
                if total % CHUNK == 0:
                    print("RECORDED_RGB", total, flush=True)
    finally:
        for cap in video.values():
            cap.release()
        policy.put(job / "replay_report.json", dict(episode=episode.name, predictions=total,
                   states=len(state), chunk=CHUNK, predicted_end=plan.predicted_end, elapsed_s=time.monotonic()-start,
                   stopped=(job / "stop.request").exists(), hardware_writes=0))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
