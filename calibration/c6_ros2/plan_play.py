"""Run an aligned plan against the offline cabinet model, without a receiver or an SDK."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path

import numpy as np
from pxr import Usd

from clearance import SCENE
from pico_device import Mock
from pico_guard import require
from plan_replay import DT_MS, encode
from plan_stream import PlanStream, Reference


class Playback:
    def __init__(self, stage, reference):
        self.device = d = Mock(stage)
        g = d.guard
        first = reference.samples[0]
        d.q = np.array(first.joints_deg)
        d.jaw = d.command = g.jaw = g.curve.register(first.gap_mm)
        g.actual[0] = [*d.q, first.gap_mm/1000]
        g.last_goal = g.actual.copy()
        g.grasp = True
        self.plan = PlanStream(reference, d)
        self.ticks = 0
        self.closed = False

    def close(self):
        self.closed = True
        if self.device.active:
            self.device.stop()
            self.device.verify_halt()

    def tick(self):
        require(not self.closed and not self.plan.done, "playback ended")
        d, plan = self.device, self.plan
        g = d.guard
        events = []
        sample = plan.reference.samples[plan.index]
        try:
            row = d.read()
            g.feedback(row, running=d.active)
            cmd = plan.request(g, start=not d.active)
            if cmd is not None and cmd.kind == "jaw":
                d.simulate(cmd)
                g.record_goal(cmd, self.ticks)
                events.append(asdict(cmd))
                cmd = plan.request(g, start=False)
                require(cmd is not None and cmd.kind == "arm", "missing paired arm event")
            if cmd is not None:
                d.simulate(cmd)
                g.record_goal(cmd, self.ticks)
                events.append(asdict(cmd))
                if cmd.kind == "arm":
                    plan.index += 1
            self.ticks += 1
            if plan.done:
                g.feedback(d.read(), running=True)
                self.close()
            return dict(tick=self.ticks, phase=sample.phase, reference_ms=sample.issue_ms,
                        events=events, frames=plan.index, simulated_feedback=row)
        except BaseException:
            self.close()
            raise


def play(reference, folder):
    runner = Playback(Usd.Stage.Open(str(SCENE)), reference)
    try:
        with (folder/"trace.jsonl").open("x") as trace:
            while not runner.plan.done:
                if (folder/"stop.request").exists():
                    raise InterruptedError("offline playback cancelled")
                trace.write(encode(runner.tick())+"\n")
    finally:
        runner.close()
    d = runner.device
    report = dict(simulation_only=True, hardware_commands=0, writes_enabled=False,
                  planner=reference.planner, packet_sha256=reference.digest,
                  frames=runner.plan.index, control_hz=1000//DT_MS,
                  duration_ms=reference.samples[-1].issue_ms,
                  simulated_ticks=runner.ticks, simulated_stops=d.stops,
                  jaw_changes=sum(c.kind=="jaw" for c in d.sent),
                  final_q_deg=d.q.tolist(), final_jaw=d.jaw)
    (folder/"result.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["plan-play"])
    parser.add_argument("plan", type=Path)
    args = parser.parse_args()
    print("PLAN_PLAY_OFFLINE", encode(play(Reference.read(args.plan), Path(os.environ["PICO_C6_OUTPUT"]))))
