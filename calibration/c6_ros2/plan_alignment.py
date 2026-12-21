"""Align the simulation reference with a stationary C6 snapshot. Offline only."""
import argparse
from dataclasses import asdict, replace
import json
import os
from pathlib import Path

import numpy as np
from pico_guard import require
from sim_ros2.pico_right import RECORD
from plan_replay import DT_MS, Model, Sample, encode, read_reference, replay


def joint_branch(q, measured, low, high):
    """One integer turn offset for the whole segment, never wrap each tick."""
    q = np.asarray(q, float)
    measured = np.asarray(measured, float)
    require(q.ndim == 2 and q.shape[1] == 6 and len(q) and measured.shape == (6,)
            and np.isfinite(q).all() and np.isfinite(measured).all(), "invalid joints")
    minimum = np.ceil((low-q.min(axis=0))/360.)
    maximum = np.floor((high-q.max(axis=0))/360.)
    require(np.all(minimum <= maximum), "no common joint branch over this trajectory")
    turns = np.clip(np.rint((measured-q[0])/360.), minimum, maximum).astype(int)
    return q+360*turns, turns


def resample_jaw(samples, scan_ms, curve):
    """Hold one quantized target per bus period. Never mix two task phases."""
    groupsize, remainder = divmod(scan_ms, DT_MS)
    require(groupsize >= 1 and remainder == 0, "scan period must align with the source clock")
    regs = []
    for i in range(0, len(samples), groupsize):
        group = samples[i:i+groupsize]
        require(all(s.phase == group[0].phase for s in group), "phase boundary within scan")
        # Match the nearest register at the midpoint of the requested gap range.
        # Keep each phase's final register, particularly before lift and release.
        gaps = [s.gap_mm for s in group]
        end = i+len(group)
        final = end == len(samples) or samples[end].phase != group[0].phase
        gap = gaps[-1] if final else (min(gaps)+max(gaps))/2
        regs.extend([curve.register(gap)]*len(group))
    return regs


def timing(samples, regs, scan):
    changes = [s.issue_ms for n,s in enumerate(samples) if n and regs[n] != regs[n-1]]
    intervals = np.diff(changes)
    return dict(changes=len(changes), shorter_than_scan=int(np.sum(intervals < scan)),
                min_interval_ms=int(intervals.min()) if len(intervals) else None)


def align(path, snapshot, folder):
    data = json.loads(path.read_text())
    record, status = json.loads(snapshot.read_text())
    session, reference, xyz = read_reference()
    require(data["simulation_only"] is True and data["source_session"] == session
            and data["control_hz"] == 20 and len(data["points"]) == len(reference),
            "mismatched simulation reference")
    samples = tuple(Sample(p["issue_ms"], p["phase"], tuple(p["joints_deg"]), p["gap_mm"])
                    for p in data["points"])
    require(all(s.issue_ms == r.issue_ms and s.phase == r.phase
                for s,r in zip(samples,reference)), "trajectory timing or phases changed")
    model = Model(samples[0])
    require(record["arm"] == "Right" and status["model"] == "C6"
            and status["moving"] == status["queue"] == 0
            and status["bus"] == record["gripper_bus"][-1]
            and record["dh"] == json.loads(RECORD.read_text())["dh"], "snapshot or calibration mismatch")
    limits = np.array(status["limits"])
    q = np.array([s.joints_deg for s in samples])
    adjusted, turns = joint_branch(q, record["q_deg"], limits[:,:,1].max(0), limits[:,:,2].min(0))
    np.testing.assert_allclose(np.diff(adjusted, axis=0), np.diff(q, axis=0), atol=1e-10, rtol=0)
    scan = status["bus"]["scan_ms"]
    curve = model.guard.curve
    original = [curve.register(s.gap_mm) for s in samples]
    regs = resample_jaw(samples, scan, curve)
    aligned = tuple(replace(s, joints_deg=tuple(joints), gap_mm=curve.mm(reg))
                    for s,joints,reg in zip(samples,adjusted,regs,strict=True))
    require([curve.register(s.gap_mm) for s in aligned] == regs, "jaw register round trip")
    require(regs[0] == record["gripper"][-1]["0x0202"], "initial gap differs")
    outputs = []
    for i,s in enumerate(aligned):
        outputs.append(dict(**asdict(s), jaw_register=regs[i],
                            jaw_changed=i>0 and regs[i]!=regs[i-1]))
    packets = tuple(model.serialize_mock(s) for s in aligned)
    checks = replay(packets, folder)
    tip = np.array([model.tip(s) for s in aligned])
    gap_error = np.abs(np.array([s.gap_mm for s in aligned])-[s.gap_mm for s in samples])
    error = np.linalg.norm(tip-xyz, axis=1)
    report = dict(simulation_only=True, hardware_commands=0, source_session=session,
                  snapshot_time=record["time"], frames=len(outputs), duration_ms=aligned[-1].issue_ms,
                  scan_ms=scan, turn_offsets=turns.tolist(),
                  before_delta_deg=(q[0]-record["q_deg"]).tolist(),
                  after_delta_deg=(adjusted[0]-record["q_deg"]).tolist(),
                  before=timing(samples,original,scan), after=timing(aligned,regs,scan),
                  peak_gap_error_mm=float(max(gap_error)), peak_tip_error_mm=float(max(error)),
                  phase_end_tip_error_mm={s.phase:float(error[i]) for i,s in enumerate(aligned)
                    if i == len(aligned)-1 or s.phase != aligned[i+1].phase}, feedback=checks)
    (folder/"plan.json").write_text(encode(dict(data, points=outputs, scan_ms=scan,
        planner=data["planner"]+"-aligned", snapshot_time=record["time"]))+"\n")
    (folder/"alignment.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["plan-align"])
    parser.add_argument("plan", type=Path)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    print("PLAN_ALIGNMENT", encode(align(args.plan, args.snapshot, Path(os.environ["PICO_C6_OUTPUT"]))))
