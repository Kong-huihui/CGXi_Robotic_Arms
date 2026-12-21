"""Preplan and compare simulation-only C6 streams. No controller connection or command publisher."""
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from queue import SimpleQueue

import numpy as np
from pxr import Usd

from pico_guard import Guard, PERIOD, require
from pico_stream import packet
from sim_ros2.official.adapter import Planner
from sim_ros2.pico_motion import Motion
from sim_ros2.pico_right import RECORD, metal_tips, midpoint

DT_MS = round(1000*PERIOD)


@dataclass(frozen=True)
class Sample:
    issue_ms: int
    phase: str
    joints_deg: tuple
    gap_mm: float


def encode(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":"))


def read_reference():
    source = os.environ.get("PICO_SIM_REFERENCE")
    require(source, "set PICO_SIM_REFERENCE to an Isaac Sim output directory")
    folder = Path(source).resolve(strict=True)
    require(folder.is_relative_to(Path.cwd()), "expected a project simulation directory")
    path = folder/"flat-path.json"
    data = json.loads(path.read_text())
    meta = json.loads((folder/"flat-pick.json").read_text())
    require(data["simulation_only"] is True and meta["simulation_only"] is True
            and data["session"] == meta["session"] and meta["plan"] == path.name
            and data["arm"] == "right" and data["control_hz"] == 20
            and DT_MS == 50 and len(data["points"]) == meta["points"] > 0,
            "inconsistent simulation source")
    samples = []
    for n, row in enumerate(data["points"], 1):
        q = row["joints_deg"]
        require(row["issue_ms"] == n*DT_MS and len(q) == 6
                and np.isfinite([*q, row["gap_mm"]]).all(), "invalid source frame")
        samples.append(Sample(n*DT_MS, row["phase"], tuple(q), row["gap_mm"]))
    return data["session"], tuple(samples), np.array([p["tip_world_mm"] for p in data["points"]])


class Model:
    def __init__(self, first):
        stage = Usd.Stage.Open("sim_ros2/flat_d455.usda")
        record = json.loads(RECORD.read_text())
        self.guard = Guard(stage, record, record["status"])
        self.arm = self.guard.models[0]
        self.tips = metal_tips(stage)
        frames = self.frames(first)
        pivot = np.linalg.solve(frames[7], np.r_[midpoint(frames, self.tips), 1.])
        self.motion = Motion(self.arm, self.guard.motion.limits, np.array(first.joints_deg), pivot)

    def frames(self, sample):
        point = np.array([[*sample.joints_deg, sample.gap_mm/1000.]])
        return self.arm.forward(self.arm.angles(point))[0]

    def tip(self, sample):
        return midpoint(self.frames(sample), self.tips)*1000

    def plan(self, reference, folder):
        # Same Lula policy as PICO. The fixed-open pivot is used for both the
        # target FK and the solver. The source joints already include jaw linkage compensation.
        g = self.guard
        worker = Planner("rmpflow", self.motion, g.low, g.high, g.joint_rate,
                         folder/"rmpflow.log", simulation=False)
        nominal = [self.motion.tool(0, np.array(s.joints_deg))[:2] for s in reference]
        targets = nominal
        passes = []
        try:
            # Offline iterative learning: update each attractor from the preceding
            # simulated pass, preserving the source timing and the opening curve.
            for _ in range(5):
                q = np.array(reference[0].joints_deg)
                velocity = np.zeros(6)
                result, corrected = [], []
                for s, goal, target in zip(reference, nominal, targets, strict=True):
                    nxt = worker.plan(q, target, q, velocity=velocity)
                    result.append(Sample(s.issue_ms, s.phase, tuple(nxt), s.gap_mm))
                    p, rot = self.motion.tool(0, nxt)[:2]
                    corrected.append((target[0]+(goal[0]-p), goal[1]*rot.inv()*target[1]))
                    velocity, q = (nxt-q)/PERIOD, nxt
                passes.append(tuple(result))
                targets = corrected
            return passes
        finally:
            worker.close()

    def serialize_mock(self, sample):
        # Exercise the PICO ABI locally and retain the jaw on the same simulated tick.
        q = np.array(sample.joints_deg)
        self.guard.limits(q)
        reg = self.guard.curve.register(sample.gap_mm)
        flange = self.guard.tcp(np.array([[*q, sample.gap_mm/1000.]]))
        data = packet(1, q, flange)
        point = data.pathData.pathPoints[0]
        return encode([sample.issue_ms, sample.phase, list(point.jointpos[:]),
                       list(point.pose[:]), reg])


def observe(inbox, delay, output):
    """Model a delayed measurement. The observer has no path back to the scheduler."""
    digest = sha256()
    count = 0
    peak_stale = 0.
    history = deque()
    with output.open("x") as stream:
        def receive():
            stamp, joints, reg = history.popleft()
            stream.write(encode(dict(source_ms=stamp, received_ms=stamp+delay*DT_MS,
                                     measured_deg=joints, jaw_register=reg))+"\n")
            return joints

        while True:
            frame = inbox.get()
            if frame is None:
                break
            digest.update((frame+"\n").encode())
            stamp, _, joints, _, reg = json.loads(frame)
            count += 1
            require(stamp == count*DT_MS, "out-of-order simulated packet")
            history.append((stamp, joints, reg))
            if len(history) > delay:
                old = receive()
                peak_stale = max(peak_stale, float(np.max(np.abs(np.subtract(joints, old)))))
        # Drain delayed reports after the last command without resending a target.
        while history:
            receive()
    return dict(delay_frames=delay, frames=count, last_feedback_ms=(count+delay)*DT_MS,
                packet_sha256=digest.hexdigest(), peak_unaligned_difference_deg=peak_stale)


def replay(packets, folder):
    """Send one precomputed packet per simulated tick to each isolated observer."""
    queues = {delay: SimpleQueue() for delay in (1, 4)}
    with ThreadPoolExecutor(max_workers=len(queues)) as pool:
        tasks = [pool.submit(observe, inbox, delay, folder/f"feedback-{delay}.jsonl")
                 for delay, inbox in queues.items()]
        try:
            for frame in packets:
                for inbox in queues.values():
                    inbox.put(frame)
        finally:
            for inbox in queues.values():
                inbox.put(None)
        reports = [task.result() for task in tasks]
    require(all(x["frames"] == len(packets) for x in reports)
            and len({x["packet_sha256"] for x in reports}) == 1, "packet mismatch")
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["plan-demo"])
    parser.parse_args()
    out = Path(os.environ["PICO_C6_OUTPUT"])
    session, reference, xyz = read_reference()
    model = Model(reference[0])
    np.testing.assert_allclose([model.tip(s) for s in reference], xyz, rtol=0, atol=.01)
    passes = model.plan(reference, out)
    plans = {"original": reference, "rmpflow": passes[-1]}
    # All planning completes and Lula exits before any simulated feedback exists.
    results = dict(simulation_only=True, source_session=session, hz=20, frames=len(reference),
                   duration_ms=reference[-1].issue_ms, hardware_commands=0,
                   feedback_model="ideal packet echo after 1 or 4 simulated ticks", plans={})
    results["pass_peak_tip_error_mm"] = [float(np.max(np.linalg.norm(
        np.array([model.tip(s) for s in plan])-xyz, axis=1))) for plan in passes]
    for name, samples in plans.items():
        folder = out/name
        folder.mkdir()
        plan = dict(simulation_only=True, source_session=session, control_hz=20, planner=name,
                    points=[asdict(s) for s in samples])
        (folder/"plan.json").write_text(encode(plan)+"\n")
        packets = tuple(model.serialize_mock(s) for s in samples)
        reports = replay(packets, folder)
        errors = np.linalg.norm(np.array([model.tip(s) for s in samples])-xyz, axis=1)
        curve = model.guard.curve
        rounded = [Sample(s.issue_ms, s.phase, s.joints_deg, curve.mm(curve.register(s.gap_mm)))
                   for s in samples]
        reg_errors = np.linalg.norm(np.array([model.tip(s) for s in rounded])-xyz, axis=1)
        phases = {s.phase: float(errors[i]) for i,s in enumerate(samples)
                  if i+1 == len(samples) or samples[i+1].phase != s.phase}
        results["plans"][name] = dict(feedback=reports, max_tip_error_mm=float(max(errors)),
            max_tip_error_after_jaw_rounding_mm=float(max(reg_errors)),
            peak_error_phase=samples[int(np.argmax(errors))].phase, phase_end_error_mm=phases)
    (out/"summary.json").write_text(json.dumps(results, indent=2, allow_nan=False)+"\n")
    print("PLAN_DEMO_COMPLETE", encode(results))


if __name__ == "__main__":
    main()
