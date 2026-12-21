"""One shot ROS 2 right-arm diagnostic. The default connected path only reads."""
import argparse
import gc
import json
import time

import numpy as np
from pxr import Usd
import rclpy

from clearance import SCENE, pose_issues, read_pose, track_frames
from g6_clearance import ClearanceError
from feedback import Feedback
from trial import begin_window, checked_tick, prepare, execute, vector
from link import Pair
from read_pose import capture, connection


def stationary(pair, stage, record, count):
    issues = pose_issues(record, live=True)
    checks, rows = [], []
    if not issues:
        models, initial, _ = read_pose(stage, record)
        plan = np.tile(np.r_[initial[0,:6], initial[0,6]*1000], (count, 1))
        # Start the timed read only when track_frames asks for its first frame.
        first = None

        def frames():
            nonlocal first
            first = time.monotonic()
            for i in range(count):
                yield read(i)
        checked = track_frames(models, initial, record["gripper"][1], plan, frames(),
                               tolerance_deg=.02)
    else:
        first = time.monotonic()

    def read(i):
        due = first + .05*i
        time.sleep(max(0., due-time.monotonic()))
        row = pair.frame(i, due+.05)
        rows.append(row)
        if (row["moving"] != 0 or row["mode"] != 103 or row["gripper"] != record["gripper"][1]
                or np.max(abs(np.subtract(row["q_deg"], record["q_deg"]))) > .02):
            raise ValueError(f"stationary feedback changed at {i}")
        return row

    for i in range(count):
        if issues:
            read(i)
        else:
            checks.append(next(checked))
        row = rows[-1]
        row["error_deg"] = float(np.max(abs(np.subtract(row["q_deg"], row["target_deg"]))))
        row["age_ms"] = 1000*(time.monotonic()-(first+i*.05))
        if row["error_deg"] > .02 or row["age_ms"] >= 50:
            raise ValueError(f"target mismatch or missed deadline at {i}")
    return dict(samples=len(rows), first=rows[0], last=rows[-1],
                max_target_error_deg=max(r["error_deg"] for r in rows),
                max_cycle_ms=max(r["age_ms"] for r in rows),
                rate_hz=(count-1)/(rows[-1]["started"]-rows[0]["started"]),
                table_min_mm=min((x.table_mm for x in checks), default=None),
                geometry_issues=issues)


def run_mock(mode, stop):
    from mock import Mock, MockLift
    stage = Usd.Stage.Open(str(SCENE))
    robot = Mock(stage) if mode == "mock" else MockLift(stage, stop=stop)
    pair = Pair(robot.read, mock=True, goal=True)
    try:
        pair.ready()
        rows = execute(pair, robot.guard, robot)
        return dict(mode=mode, namespace=pair.ns, motion_requests=0, simulated_requests=1,
                    plan=robot.summary, feedback=rows)
    finally:
        pair.close()


MOCKS = ("mock", "lift-mock", "final-mock")
CHECKS = ("preflight", "lift-check", "final-check")
MOVES = ("trial", "lift", "final-lift")
MODES = ("read", *MOCKS, *CHECKS, *MOVES)


def run(mode, site_verified=False, second_stop=False):
    if mode not in MODES:
        raise ValueError("unknown session mode")
    if second_stop and not mode.startswith("final-"):
        raise ValueError("this mode does not accept a second stop")
    stop = 2 if second_stop else int(mode.startswith("final-"))
    if mode in MOCKS:
        return run_mock(mode, stop)
    lift = mode in ("lift-check", "lift", "final-check", "final-lift")
    if mode in MOVES and not site_verified:
        raise ValueError("site conditions and live tool refresh must be independently verified")
    stage = Usd.Stage.Open(str(SCENE))
    with connection() as (sdk, handle):
        trial = mode != "read"
        reader = Feedback(sdk, handle, trial=trial)
        pair = Pair(lambda: reader.read(watch_bus=trial), goal=trial)
        collect = gc.isenabled()
        try:
            pair.ready()
            record = capture(sdk, handle)
            status = reader.status()
            result = dict(mode=mode, motion_requests=0, namespace=pair.ns,
                          time=record["time"], ip=record["ip"], tool=record["tool"],
                          offset=record["offset"], cabinet=status, versions=reader.versions,
                          gripper=record["gripper"],
                          q_deg=record["q_deg"], controller_dh=record["dh"])
            if not trial:
                result["feedback"] = stationary(pair, stage, record, 40)
            else:
                issues = pose_issues(record, live=True)
                if issues:
                    return dict(result, blocked=issues)
                if lift:
                    from lift import LiftDrive, prepare_lift, tcp_limits
                    guard, result["plan"] = prepare_lift(stage, record, status, reader,
                                                        stop=stop)
                else:
                    guard, result["plan"] = prepare(stage, record, status, live=True)
                last = reader.read()
                if (np.max(abs(vector(last["target_deg"])-record["q_deg"])) > .003
                        or last["mode"] != 103 or last["moving"] or last["gripper"] != record["gripper"][1]):
                    raise ValueError("unexpected initial target or gripper")
                if lift and collect:
                    # Bound the timed section to 445 frames. Avoid unpredictable
                    # cyclic GC pauses while still freeing reference-counted data.
                    gc.collect()
                    gc.disable()
                if mode in CHECKS:
                    _, epoch = begin_window(pair, guard, time.monotonic, pair.read)
                    try:
                        for i in range(260 if lift else 10):
                            checked_tick(pair, guard, i, epoch+i*.05, time.monotonic, time.sleep,
                                         reader.sample_bus)
                    except (ValueError, TimeoutError, RuntimeError, ClearanceError) as exc:
                        return dict(result, blocked=[str(exc)], feedback=guard.trace,
                                    last_received=guard.last_row)
                    result["feedback"] = guard.trace
                elif mode in MOVES and site_verified:
                    from drive import Drive
                    # Recheck after ROS discovery and geometric preflight. No recovery.
                    if reader.status() != status:
                        raise ValueError("cabinet changed before trial")
                    if lift and tcp_limits(reader) != result["plan"]["tcp_limits"]:
                        raise ValueError("TCP limits changed before lift")
                    result["site_verified"] = site_verified
                    drive = (LiftDrive if lift else Drive)(reader, guard)
                    try:
                        result["feedback"] = execute(pair, guard, drive, synchronize=pair.read,
                                                     sample_bus=reader.sample_bus)
                    except BaseException as exc:
                        result.update(blocked=[str(exc)], motion_requests=int(drive.requested),
                                      stop_confirmed=drive.stop_confirmed,
                                      last_received=guard.last_row, feedback=guard.trace)
                        print("\nC6_ABORT="+json.dumps(result, allow_nan=False), flush=True)
                        raise
                    result["motion_requests"] = 1
                    result["end_readback"] = drive.end_readback
            if reader.status() != status:
                raise ValueError("cabinet settings changed")
            return result
        finally:
            if collect:
                gc.enable()
            pair.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("--site-verified", action="store_true",
                        help="only after verifying isolation, stop response and live tool heartbeat on site")
    parser.add_argument("--from-second-stop", action="store_true",
                        help="select only the separately measured second stop")
    args = parser.parse_args()
    rclpy.init(args=[])
    try:
        result = run(args.mode, args.site_verified, args.from_second_stop)
    except (ValueError, TimeoutError, RuntimeError, ClearanceError) as exc:
        raise SystemExit(f"BLOCK: {exc}") from exc
    finally:
        rclpy.try_shutdown()
    print("\nC6_RESULT="+json.dumps(result, allow_nan=False), flush=True)
    if result.get("blocked"):
        raise SystemExit("BLOCK: " + ", ".join(result["blocked"]))


if __name__ == "__main__":
    main()
