"""Replay aligned C6 recordings to the edge, without any live device or SDK."""
import argparse
import json
import math
import time
from pathlib import Path

import cv2
import numpy as np

from client import Client

VIEWS = ("beam", "right_wrist")


def frames(episode, start, end, indices):
    # Frame numbers are per recording. The two cameras need not agree.
    video = {}
    last = dict.fromkeys(VIEWS, -1)
    try:
        for name in VIEWS:
            path = episode / "raw" / (name + ".mp4")
            cap = video[name] = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
            if not cap.isOpened():
                raise OSError(f"Cannot open {path}")
        for i in range(start, end):
            pair = []
            for name, cap in video.items():
                idx = int(indices[name][i])
                if idx <= last[name]:
                    raise ValueError(f"Non-advancing {name} frame {idx} at step {i}")
                while last[name] < idx:
                    if not cap.grab():
                        raise EOFError(f"Missing {name} frame {idx}")
                    last[name] += 1
                ok, bgr = cap.retrieve()
                if not ok or bgr.shape != (240, 424, 3) or bgr.dtype != np.uint8:
                    raise ValueError(f"Invalid {name} frame {idx}")
                pair.append(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
            yield i, last.copy(), pair
    finally:
        for cap in video.values():
            cap.release()


def stats(values):
    if not values:
        return None
    return dict(mean=float(np.mean(values)), p50=float(np.median(values)),
                p95=float(np.percentile(values, 95)), p99=float(np.percentile(values, 99)),
                maximum=max(values))


def replay(args):
    with np.load(args.episode / "aligned.npz", allow_pickle=False) as data:
        state = data["state"]
        indices = {k: data[k + "_index"] for k in VIEWS}
    if state.ndim != 2 or state.shape[1] != 7 or not np.isfinite(state).all():
        raise ValueError("Expected seven finite state features")
    if not 0 <= args.start < len(state) or args.steps < 0 or not 0 < args.hz < math.inf:
        raise ValueError("Invalid start, steps or rate")
    end = min(len(state), args.start + args.steps) if args.steps else len(state)
    ref = {}
    if args.reference:
        with args.reference.open() as source:
            for line in source:
                row = json.loads(line)
                ref[row["index"]] = row
    period = 1 / args.hz
    args.out.mkdir(exist_ok=False, parents=True)
    summary = dict(mode="recorded_replay", episode=str(args.episode), hardware_writes=0,
                   host=args.host, bind=args.bind, port=args.port, quality=args.quality,
                   hz=args.hz, start=args.start, planned=end-args.start, attempted=0,
                   predicted_end=None, status="failed", reference=str(args.reference) if args.reference else None)
    metrics = {k: [] for k in ("latency_ms", "rtt_ms", "total_ms", "image_bytes",
                               "request_ms", "send_interval_ms", "start_lag_ms",
                               "reference_joint_mae_deg", "reference_gap_error_mm")}
    first = last = done = None
    stream = frames(args.episode, args.start, end, indices)
    try:
        with (args.out / "predictions.jsonl").open("x", buffering=1) as log, \
                Client(args.host, args.bind, args.port, args.quality) as client:
            summary.update(codec=client.codec,crf=client.crf if client.codec=="h264rgb" else None,
                           quality=args.quality if client.codec=="jpeg" else None)
            for i, ids, pair in stream:
                obs = state[i].tolist()
                # Never burst requests to catch up after a slow response.
                if last is not None:
                    time.sleep(max(0., last + period - time.monotonic()))
                before = time.monotonic()
                if first is None:
                    if args.prime:
                        prime=client.predict(obs,*pair)
                        summary["warmup_ms"]=prime["total_ms"]
                        summary["warmup_image_bytes"]=prime["image_bytes"]
                        client.reset()
                        before=time.monotonic()
                    first = before
                summary["attempted"] += 1
                reply = client.predict(obs, *pair)
                after = time.monotonic()
                a = np.asarray(reply["action"], dtype=float)
                raw = np.asarray(reply["actions"], dtype=float)
                if a.shape != (7,) or raw.shape != (40, 7) or not np.isfinite(a).all() \
                        or not np.isfinite(raw).all() or not math.isfinite(reply["remaining"]):
                    raise ValueError(f"Invalid policy response at {i}")
                values = {k: reply[k] for k in ("latency_ms", "rtt_ms", "total_ms", "image_bytes")}
                values["request_ms"] = (after-before)*1000
                values["start_lag_ms"] = (before-first-(i-args.start)*period)*1000
                if last is not None:
                    values["send_interval_ms"] = (before-last)*1000
                if i in ref:
                    if ref[i]["frames"] != ids:
                        raise ValueError(f"Reference frame mismatch at {i}")
                    delta = np.abs(a - np.asarray(ref[i]["action"], dtype=float))
                    values["reference_joint_mae_deg"] = float(np.mean(delta[:6]))
                    values["reference_gap_error_mm"] = float(delta[6])
                # Keep scoring all requested frames even after the predicted endpoint.
                if reply["remaining"] <= 20 and summary["predicted_end"] is None:
                    summary["predicted_end"] = i + max(1, round(reply["remaining"]))
                row = {**reply, **values, "index": i, "frames": ids, "state": obs,
                       "start_s": before-first, "late_100ms": after-before >= .100,
                       "over_period": after-before > period}
                print(json.dumps(row, allow_nan=False, separators=(",", ":")), file=log)
                for k, v in values.items():
                    metrics[k].append(v)
                last, done = before, after
        summary["status"] = "complete"
    except BaseException as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        stream.close()
        req = metrics["request_ms"]
        n = len(req)
        elapsed = done-first if n else 0.
        summary.update(responses=n, elapsed_s=elapsed,
                       actual_hz=(n-1)/(last-first) if n > 1 else None,
                       payload_mbps=sum(metrics["image_bytes"])*8e-6/elapsed if elapsed else None,
                       period_misses=sum(t > 1000*period for t in req),
                       deadline_misses_100ms=sum(t >= 100 for t in req),
                       reference_matches=len(metrics["reference_joint_mae_deg"]),
                       **{k: stats(v) for k, v in metrics.items()})
        report = json.dumps(summary, indent=2, allow_nan=False)
        (args.out / "summary.json").write_text(report + "\n", encoding="utf-8")
        print(report, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--bind", required=True)
    parser.add_argument("--port", type=int, default=22709)
    parser.add_argument("--quality", type=int, default=75)
    parser.add_argument("--episode", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--steps", type=int, default=0, help="0 means to end of recording")
    parser.add_argument("--hz", type=float, default=20.)
    parser.add_argument("--reference", type=Path, help="Local replay predictions.jsonl for the same episode")
    parser.add_argument("--prime",action="store_true",help="Transport first pair once and reset ACT before scoring")
    cv2.setNumThreads(1)
    replay(parser.parse_args())


if __name__ == "__main__":
    main()
