"""Offline geometry checks. Input paths must include the measured starting point."""
import argparse
import json
from pathlib import Path
import sys
import time
from typing import NamedTuple

import numpy as np
from pxr import Usd

from compare import ROOT, SCENE, add_tool, arm_poses, rotate, transform
sys.path.insert(0, str(ROOT.parent))
from g6_clearance import BODIES, ClearanceError, Workcell, TABLE_MARGIN


def right_models(stage, dh):
    """Check both unresolved gripper roll signs in the 540 mm calibration."""
    base = np.array(json.loads((ROOT/"results/plate540/base_to_world_mm.json").read_text()))
    base[:3, 3] /= 1000
    pre = [base]
    for alpha, a, d, theta, beta in np.asarray(dh).reshape(5, 6).T:
        pre.append(rotate("y", beta) @ rotate("x", alpha)
                   @ transform(t=[a/1000, 0, d/1000]) @ rotate("z", theta))
    return [Workcell(stage, right_frames=(pre, rotate("z", roll))) for roll in (90, -90)]


def grip_ready(grip, *, allow_held=False, allow_drop=False):
    return (isinstance(grip, dict) and set(grip) == {"0x0200", "0x0201", "0x0202"}
            and all(type(v) is int for v in grip.values())
            and grip["0x0200"] == 1
            and (grip["0x0201"] == 1 or (allow_held and grip["0x0201"] == 2)
                 or (allow_drop and grip["0x0201"] == 3))
            and 0 <= grip["0x0202"] <= 1000)


def pose_issues(record, *, live=False, allow_held=False, allow_drop=False):
    """Old offline captures predate the bus query. Never treat zeroed registers as a gap."""
    reference = json.loads((ROOT/"poses/P6.json").read_text())
    issues = []
    if record.get("arm") != "Right" or record.get("ip") != reference["ip"]:
        issues.append("no matching right-arm calibration")
    if record.get("tool") != reference["tool"] or record.get("offset") != reference["offset"]:
        issues.append("active TCP differs from calibrated CGXI_LB_AG")
    if record.get("dh") != reference["dh"]:
        issues.append("controller DH differs from calibration")
    bus = record.get("gripper_bus")
    if live or "gripper_bus" in record:
        if (not isinstance(bus, list) or len(bus) != 2 or bus[0] != bus[1]
                or not isinstance(bus[0], dict) or type(bus[0].get("operate")) is not int
                or bus[0]["operate"] != 0 or bus[0].get("port") != 1
                or bus[0].get("slave") != 1 or bus[0].get("scan_ms") != 100):
            issues.append("cabinet RS485-1 Modbus missing, changed or not Start (0)")
    grips = record.get("gripper")
    if (not isinstance(grips, list) or len(grips) != 2
            or not all(grip_ready(g, allow_held=allow_held, allow_drop=allow_drop) for g in grips)
            or grips[0] != grips[1]):
        issues.append("gripper not initialized, not settled or reading invalid")
    return issues


def read_pose(stage, record, *, allow_held=False, allow_drop=False):
    issues = pose_issues(record, allow_held=allow_held, allow_drop=allow_drop)
    if issues:
        raise ValueError(", ".join(issues))
    links = arm_poses(stage, record, True)
    tip, gap = add_tool(stage, links, record, gripper_roll_deg=90)
    models = right_models(stage, record["dh"])
    point = np.array([[*record["q_deg"], gap/1000]])
    base = models[0].pre[0, 0].copy()
    base[:3, 3] *= 1000
    expected = base @ np.stack([links[k] for k in BODIES])
    expected[:, :3, 3] /= 1000
    np.testing.assert_allclose(models[0].forward(models[0].angles(point))[0], expected,
                               rtol=0, atol=1e-7)
    return models, point, (base @ np.r_[tip, 1])[:3]


def inspect(stage, path):
    models, point, tip = read_pose(stage, json.loads(path.read_text()))
    bounds = []
    for model in models:
        table, _ = model.distances(*model.boxes(model.forward(model.angles(point))))
        bounds.append((table.min(), model.labels[table.argmin()]))
    low, label = min(bounds)
    print(path.stem, "tip mm", tip.round(2), label, "lower bound mm", round(1000*low, 2),
          "BLOCK" if low <= TABLE_MARGIN else "clear of plane")
    if low > TABLE_MARGIN:
        for model in models:
            model.segment(point, point, path.stem)
    return low


def check_path(models, points):
    # Rows: J1..6 in degrees, measured/planned opening in mm.
    data = np.asarray(points, dtype=float)
    if data.ndim != 2 or data.shape[1] != 7 or len(data) < 2:
        raise ValueError("Provide a measured start and at least one target, seven values per row")
    data = data[:, None, :].copy()
    data[..., 6] /= 1000
    for i, (start, end) in enumerate(zip(data, data[1:]), 1):
        for model in models:
            model.segment(start, end, f"right segment {i}")


class CheckedFrame(NamedTuple):
    next_index: int | None
    table_mm: float
    error_deg: float
    age_ms: float


def track_frames(models, initial, gripper, rows, frames, *, tolerance_deg, clock=time.monotonic):
    """Compare fixed-grip readings with a 20 Hz reference, returning indices only.

    Each yield accounts for one checked feedback frame. Exceptions close the
    iterator permanently. No point follows a missing frame or the final check.
    """
    plan = np.array(rows, dtype=float, copy=True)
    if len(models) != 2 or not grip_ready(gripper) or not np.isfinite(tolerance_deg) or tolerance_deg <= 0:
        raise ValueError("Need both right-arm models, a gripper reading and a positive tolerance")
    if (plan.ndim != 2 or plan.shape[1] != 7 or len(plan) < 2
            or not np.isfinite(plan).all()
            or not np.allclose(plan[0, :6], initial[0, :6], rtol=0, atol=1e-8)
            or not np.allclose(plan[:, 6], initial[0, 6]*1000, rtol=0, atol=1e-8)):
        raise ValueError("Expected measured start and unchanged gripper opening")
    check_path(models, plan)
    plan[:, 6] /= 1000
    frames = iter(frames)
    last = initial.copy()
    last_end = epoch = None
    for i, expected in enumerate(plan):
        frame = next(frames, None)
        if frame is None:
            raise ValueError(f"Frame {i}: incomplete feedback stream")
        start, end = frame["started"], frame["received"]
        if (frame["index"] != i or not np.isfinite([start, end]).all() or end < start
                or (last_end is not None and start <= last_end)):
            raise ValueError(f"Frame {i}: missing or unordered feedback")
        if not grip_ready(frame["gripper"]) or frame["gripper"] != gripper:
            raise ValueError(f"Frame {i}: gripper feedback changed or missing")
        q = np.asarray(frame["q_deg"], dtype=float)
        if q.shape != (6,) or not np.isfinite(q).all():
            raise ValueError(f"Frame {i}: invalid joint feedback")
        if epoch is None:
            epoch = start
        point = initial.copy()
        point[0, :6] = q
        bound = float("inf")
        following = i+1 if i+1 < len(plan) else None
        for model in models:
            model.segment(last, point, f"feedback {i}")
            table, _ = model.distances(*model.boxes(model.forward(model.angles(point))))
            bound = min(bound, table.min())
            if following is not None:
                model.segment(point, plan[following:following+1], f"tracking {i}")
        error = np.max(abs(q - expected[:6]))
        if error > tolerance_deg:
            raise ValueError(f"Frame {i}: tracking error {error:.5f} deg")
        now = clock()
        # Do not reset the deadline when late frames accumulate.
        due = epoch + i*.05
        if not (end <= now < min(start, due)+.05 and start > due-.025):
            raise ValueError(f"Frame {i}: stale feedback or invalid timestamp")
        last_end, last = end, point
        yield CheckedFrame(following, 1000*bound, float(error), 1000*(now-start))


def check_stationary(stage, stream, clock=time.monotonic):
    """Live read-only diagnostic on one host. No motion or stop channel."""
    def receive(prefix):
        for line in stream:
            if line.startswith(prefix):
                return json.loads(line[len(prefix):])
            if line.startswith("POSE_"):
                raise ValueError("Unexpected feedback record")
        raise ValueError("Incomplete feedback stream")

    record = receive("POSE_REF=")
    models, initial, tip = read_pose(stage, record)
    row = np.r_[initial[0, :6], initial[0, 6]*1000]
    rows = np.tile(row, (40, 1))
    frames = (receive("POSE_FRAME=") for _ in rows)
    checks = list(track_frames(models, initial, record["gripper"][-1], rows, frames,
                               tolerance_deg=.02, clock=clock))
    return dict(read_only=True, reference_time=record["time"], samples=len(checks),
                starting_tip_mm=tip.tolist(), sampled_table_min_mm=min(c.table_mm for c in checks),
                max_read_and_check_ms=max(c.age_ms for c in checks),
                max_joint_drift_deg=max(c.error_deg for c in checks))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--path", type=Path, help="JSON array of [J1, ..., J6, gap_mm] rows")
    group.add_argument("--snapshot", type=Path, help="one read-only pose or force inspection")
    group.add_argument("--stationary-feedback", action="store_true",
                       help="check the local timed stream from observe_pose.py")
    args = ap.parse_args()
    stage = Usd.Stage.Open(str(SCENE))
    if args.stationary_feedback:
        print(json.dumps(check_stationary(stage, sys.stdin), allow_nan=False, indent=2))
    elif args.path:
        record = json.loads((ROOT/"poses/P6.json").read_text())
        check_path(right_models(stage, record["dh"]), json.loads(args.path.read_text()))
        print("Right-arm geometry passed for both roll signs. No motion or force control.")
    elif args.snapshot:
        if inspect(stage, args.snapshot) <= TABLE_MARGIN:
            raise SystemExit(1)
    else:
        # Independent calibration samples, never concatenate into a commanded motion.
        for path in sorted((ROOT/"poses").glob("P*.json")):
            inspect(stage, path)


if __name__ == "__main__":
    try:
        main()
    except (ClearanceError, ValueError) as exc:
        raise SystemExit(f"BLOCK: {exc}")
