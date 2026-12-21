"""Read verified reference samples for offline playback. No SDK or standalone launcher."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from pico_device import Mock
from pico_guard import AT_TARGET_COUNTS, PERIOD, Q_TOL, Request, require
from plan_alignment import resample_jaw
from plan_replay import Model, Sample, read_reference
from plan_shadow import load
from sim_ros2.pico_right import RECORD


@dataclass(frozen=True)
class Reference:
    source: str
    planner: str
    digest: str
    scan_ms: int
    samples: tuple

    @classmethod
    def read(cls, path, *, raw=None):
        path = path.resolve(strict=True)
        data = load(path, raw=raw)
        report_path = (path.parent/"alignment.json").resolve(strict=True)
        require(report_path.parent == path.parent, "expected adjacent alignment report")
        report = json.loads(report_path.read_text())
        session, original, _ = read_reference()
        model = Model(original[0])
        require(data["planner"] in ("original-aligned", "rmpflow-aligned")
                and data["source_session"] == report["source_session"] == session
                and data["scan_ms"] == report["scan_ms"]
                and data["snapshot_time"] == report["snapshot_time"]
                and report["simulation_only"] is True and report["hardware_commands"] == 0
                and report["frames"] == len(data["points"]) == len(original),
                "expected a matching plan-align output")
        registers = resample_jaw(original, data["scan_ms"], model.guard.curve)
        digest = sha256()
        samples = []
        for i, (p, src, reg) in enumerate(zip(data["points"], original, registers, strict=True)):
            require(p["phase"] == src.phase and p["issue_ms"] == src.issue_ms
                    and p["jaw_register"] == reg and p["gap_mm"] == model.guard.curve.mm(reg)
                    and p["jaw_changed"] is (i > 0 and reg != registers[i-1]),
                    f"invalid aligned frame {i}")
            sample = Sample(src.issue_ms, src.phase, tuple(p["joints_deg"]), p["gap_mm"])
            digest.update((model.serialize_mock(sample)+"\n").encode())
            samples.append(sample)
        checks = report["feedback"]
        require(len(checks) == 2 and all(x["packet_sha256"] == digest.hexdigest()
                and x["frames"] == len(samples) for x in checks), "aligned packet mismatch")
        return cls(session, data["planner"], digest.hexdigest(), data["scan_ms"], tuple(samples))


class PlanStream:
    """Bind to simulated feedback. Only an acknowledged arm packet consumes a frame."""
    def __init__(self, reference, device):
        require(type(device) is Mock, "simulation only")
        g = device.guard
        require(g.settings.hz == 20 and g.rmpflow is None and g.grasp and not g.fixed_jaw,
                "wrong grasp mode or online planner for reference")
        require(device.record["arm"] == "Right" and device.status["model"] == "C6"
                and device.record["dh"] == json.loads(RECORD.read_text())["dh"]
                and device.status["bus"]["scan_ms"] == reference.scan_ms,
                "plan and cabinet calibration or scan mismatch")
        self.reference = reference
        self.index = 0
        self.regs = tuple(g.curve.register(s.gap_mm) for s in reference.samples)
        self.check_start(g)
        q = np.array([s.joints_deg for s in reference.samples])
        g.limits(q)
        require(np.all(np.abs(np.diff(q, axis=0)) <= g.joint_rate*PERIOD),
                "trajectory exceeds cabinet joint rates")

    def check_start(self, g):
        delta = np.subtract(self.reference.samples[0].joints_deg, g.actual[0, :6])
        require(np.max(abs(delta)) <= Q_TOL, f"plan start differs, delta_deg={delta.tolist()}")
        require(g.held_at is None and g.jaw_since is None
                and abs(self.regs[0]-g.jaw) <= AT_TARGET_COUNTS
                and g.command_reg in (None, self.regs[0]), "plan initial jaw differs")

    @property
    def done(self):
        return self.index == len(self.regs)

    def request(self, g, start):
        require(not self.done, "plan ended")
        if start:
            require(self.index == 0, "no plan restart")
            self.check_start(g)
            return Request("start", tuple(g.actual[0, :6]), g.command_reg)
        point = self.reference.samples[self.index]
        target = self.regs[self.index]
        reg = g.command_reg
        if g.held_at is not None:
            # Never tighten a detected grasp. Release only during the planned open phase.
            reg = g.jaw
            if point.phase in ("retreat", "rest"):
                require(g.opening and g.jaw_since is not None, "object still held after open phase")
                return None
            if point.phase != "open" or target <= reg + AT_TARGET_COUNTS:
                target = g.command_reg
        if target != g.command_reg:
            if g.jaw_since is not None:
                return None
            return Request("jaw", tuple(g.last_goal[0, :6]), target)
        return Request("arm", point.joints_deg, reg)
