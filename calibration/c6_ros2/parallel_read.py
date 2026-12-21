"""Stationary A/B benchmark. No command publisher, actuator writes or retries."""
import json
import math
import os
from pathlib import Path
import statistics
import time

import numpy as np
from pxr import Usd
import rclpy

from clearance import SCENE
from parallel_feedback import ParallelPair, snapshot
from pico_device import ReadOnly, STOPPED
from pico_guard import require
from read_pose import connection

clock = time.monotonic
BLOCK = 40
# Both connections stay open. Only the primary issues requests in serial blocks.
PATTERN = (False, True, True, False, True, False, False, True)


def stationary(d, row):
    require(row["path_status"] in STOPPED and d.guard.feedback(row, running=False),
            "not idle")
    require(row["gripper"] == d.record["gripper"][-1], "jaw changed")
    require(np.max(abs(d.guard.actual - d.guard.origin)) < .015, "position drift")


def stats(values):
    data = sorted(values)
    return dict(mean_ms=round(statistics.mean(data), 3),
                p95_ms=round(data[math.ceil(.95*len(data))-1], 3),
                max_ms=round(data[-1], 3), over_50_ms=sum(x>50 for x in data))


def benchmark(d, pair, initial, output):
    rows = []
    last = 0.
    with (output/"frames.jsonl").open("x", buffering=1) as trace:
        for parallel in PATTERN:
            # Each reader's configuration expires naturally during a gap.
            for _ in range(BLOCK):
                time.sleep(max(0, last+.050-clock()))
                start = last = clock()
                row = pair.frame(len(rows), start+.100, streaming=True, serial=not parallel)
                stationary(d, row)
                require(row["jaw_command"] == initial["jaw_command"], "command changed")
                elapsed = 1000*(clock()-start)
                require(elapsed < 200, "late frame")
                row.update(parallel=parallel, total_ms=elapsed)
                trace.write(json.dumps(row, allow_nan=False)+"\n")
                rows.append(row)
            print("dual" if parallel else "serial", stats([r["total_ms"] for r in rows[-BLOCK:]]))
    report = {}
    for parallel in (False, True):
        group = [r for r in rows if r["parallel"] == parallel]
        report["dual" if parallel else "serial"] = dict(
            frames=len(group), config_reads=sum(not r["bus_cached"] for r in group),
            **stats([r["total_ms"] for r in group]))
    report["overlapping_frames"] = sum(r.get("overlap_ms",0)>0 for r in rows)
    report["max_joint_drift_deg"] = float(np.max(abs(np.array([r["q_deg"] for r in rows])
                                                      - initial["q_deg"])))
    return report


def main():
    require(os.environ.get("PICO_C6_DIRECT") == "parallel-read", "use the locked launcher")
    output = Path(os.environ["PICO_C6_OUTPUT"])
    with connection() as link:
        d = ReadOnly(Usd.Stage.Open(str(SCENE)), *link)
        initial = snapshot(d)
        pair = ParallelPair(d)
        try:
            pair.ready()
            report = benchmark(d, pair, initial, output)
        finally:
            pair.close()
        final = snapshot(d)
        require(d.reader.status() == d.status, "cabinet settings changed")
        report.update(mode=final["mode"], moving=final["moving"], queue=d.status["queue"],
                      jaw=final["jaw_command"], sdk=d.reader.versions, motion_requests=0)
    (output/"report.json").write_text(json.dumps(report, indent=2)+"\n")
    print(json.dumps(report))


if __name__ == "__main__":
    rclpy.init(args=[])
    try:
        main()
    finally:
        rclpy.try_shutdown()
