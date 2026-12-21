"""Read-only timing audit. The simulation reference never reaches a device command API."""
import argparse
import json
import os
from pathlib import Path
import time

import numpy as np
import rclpy
from pxr import Usd

from parallel_feedback import ParallelPair, snapshot
from parallel_read import stationary, stats
from pico_device import ReadOnly
from pico_guard import PERIOD, require
from read_pose import connection
from sim_ros2.pico_right import metal_tips, midpoint


def load(path, *, raw=None):
    path = path.resolve(strict=True)
    require(path.is_relative_to(Path.cwd()), "expected a project plan")
    plan = json.loads(path.read_bytes() if raw is None else raw)
    points = plan["points"]
    require(plan["simulation_only"] is True and plan["control_hz"] == 20 and points,
            "expected a simulated 20 Hz reference")
    require(all(p["issue_ms"] == 50*i for i,p in enumerate(points,1)), "unsorted plan")
    q = np.array([p["joints_deg"] for p in points], dtype=float)
    require(q.shape == (len(points),6) and np.isfinite(q).all(), "invalid trajectory")
    return plan


def audit(device, plan, folder):
    require(type(device) is ReadOnly, "read-only audit")
    initial = snapshot(device)
    points = plan["points"]
    registers = [device.guard.curve.register(p["gap_mm"]) for p in points]
    changes = [p["issue_ms"] for n,p in enumerate(points) if n and registers[n] != registers[n-1]]
    scan = device.status["bus"]["scan_ms"]
    start_delta = np.subtract(points[0]["joints_deg"], initial["q_deg"])
    wrapped = (start_delta+180.) % 360.-180.
    report = dict(source=plan["source_session"], planner=plan["planner"], writes_enabled=False,
                  motion_requests=0, gripper_writes=0, measured_start_deg=initial["q_deg"],
                  first_frame_delta_deg=start_delta.tolist(), modulo_delta_deg=wrapped.tolist(),
                  scan_ms=scan, jaw_changes=len(changes),
                  consecutive_changes_faster_than_scan=int(np.sum(np.diff(changes)<scan)),
                  jaw_register=initial["gripper"]["0x0202"])
    (folder/"comparison.json").write_text(json.dumps(report,indent=2))
    reads,starts = [],[]
    pair = ParallelPair(device)
    try:
        pair.ready()
        with (folder/"feedback.jsonl").open("x",buffering=1) as log:
            due = time.monotonic()
            for i, point in enumerate(points):
                time.sleep(max(0., due-time.monotonic()))
                if (folder/"stop.request").exists():
                    raise InterruptedError("audit cancelled")
                start = time.monotonic()
                # Re-read the slave configuration when the simulated jaw changes or holds.
                reuse = point["phase"] in ("settle", "approach", "rest")
                row = pair.frame(i, start+.100, streaming=reuse)
                stationary(device, row)
                require(row["jaw_command"] == initial["jaw_command"], "jaw target changed")
                reads.append(1000*(time.monotonic()-start))
                starts.append(start)
                log.write(json.dumps(dict(reference_ms=point["issue_ms"], phase=point["phase"],
                                          read_ms=reads[-1], feedback=row),allow_nan=False)+"\n")
                due = start+PERIOD
    finally:
        pair.close()
    final = snapshot(device)
    report.update(frames=len(reads),read=stats(reads),
                  hz=(len(starts)-1)/(starts[-1]-starts[0]) if len(starts)>1 else None,
                  final_mode=final["mode"],moving=final["moving"],queue_empty=device.queue_empty(),
                  final_q_deg=final["q_deg"],final_gripper=final["gripper"])
    return report


def capture_start(device, stage, folder):
    """Retain the stationary snapshot format consumed by plan-align."""
    require(type(device) is ReadOnly, "read-only snapshot")
    snapshot(device)
    pair = ParallelPair(device)
    elapsed = []
    try:
        pair.ready()
        due = time.monotonic()
        with (folder/"feedback.jsonl").open("x") as log:
            for i in range(8):
                time.sleep(max(0., due-time.monotonic()))
                if (folder/"stop.request").exists():
                    raise InterruptedError("snapshot cancelled")
                start = time.monotonic()
                row = pair.frame(i, start+.100, streaming=i > 0)
                stationary(device, row)
                elapsed.append(1000*(time.monotonic()-start))
                log.write(json.dumps(row, allow_nan=False)+"\n")
                due = start+PERIOD
    finally:
        pair.close()
    snapshot(device)
    (folder/"start.json").write_text(json.dumps([device.record, device.status], allow_nan=False))
    g = device.guard
    links = g.models[0].forward(g.models[0].angles(g.origin))[0]
    xyz = midpoint(links, metal_tips(stage))*1000
    return dict(writes_enabled=False, motion_requests=0, gripper_writes=0,
                world_mm_xyzw=[*xyz.tolist(), *g.start[1].as_quat().tolist()],
                feedback_frames=len(elapsed), max_read_ms=max(elapsed), gap_mm=device.guard.width)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["plan-shadow","plan-snapshot","pose-check"])
    parser.add_argument("plan",type=Path,nargs="?")
    args=parser.parse_args()
    require(os.environ.get("PICO_C6_DIRECT")==args.mode, "use locked wired launcher")
    require((args.mode=="plan-shadow") == bool(args.plan), "only plan-shadow takes a plan")
    plan=load(args.plan) if args.plan else None
    folder=Path(os.environ["PICO_C6_OUTPUT"])
    rclpy.init(args=[])
    try:
        with connection() as link:
            stage=Usd.Stage.Open("sim_ros2/flat_d455.usda")
            device=ReadOnly(stage,*link)
            result=audit(device,plan,folder) if plan else capture_start(device,stage,folder)
        (folder/"result.json").write_text(json.dumps(result,indent=2,allow_nan=False))
        print("PLAN_SHADOW_READ_ONLY",json.dumps(result))
    except BaseException as exc:
        (folder/"blocked").write_text(repr(exc))
        raise
    finally:
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
