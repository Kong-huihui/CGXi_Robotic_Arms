"""Offline plan tests. Optional argument is an aligned pick plan."""
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory

import numpy as np
from pxr import Usd

from clearance import SCENE
from g6_clearance import ClearanceError
from pico_device import Cabinet, Mock
from plan_alignment import align
from plan_play import Playback, play
from plan_replay import read_reference
from plan_stream import PlanStream, Reference


class StreamTests(unittest.TestCase):
    path = None

    @classmethod
    def setUpClass(cls):
        assert [name for _, name in socket.if_nameindex()] == ["lo"]
        cls.stage = Usd.Stage.Open(str(SCENE))
        out = Path(os.environ["PICO_C6_OUTPUT"])
        if cls.path is None:
            session, samples, _ = read_reference()
            base = Mock(cls.stage)
            for jaw in base.record["gripper"]:
                jaw["0x0202"] = base.guard.curve.register(samples[0].gap_mm)
            (out/"snapshot.json").write_text(json.dumps([base.record, base.status]))
            (out/"source.json").write_text(json.dumps(dict(simulation_only=True, control_hz=20,
                planner="original", source_session=session, points=[asdict(s) for s in samples])))
            align(out/"source.json", out/"snapshot.json", out)
            cls.path = out/"plan.json"
        cls.reference = Reference.read(cls.path)

    def setUp(self):
        self.loop = Playback(self.stage, self.reference)
        self.robot = self.loop.device
        self.plan = self.loop.plan
        self.g = self.robot.guard

    def finish_plan(self):
        for _ in range(len(self.plan.regs)+60):
            if self.loop.closed:
                break
            self.loop.tick()
        self.assertTrue(self.plan.done)
        self.assertEqual(self.robot.stops, 1)
        self.assertEqual([c.joints for c in self.robot.sent if c.kind=="arm"],
                         [s.joints_deg for s in self.reference.samples])
        self.assertEqual([c.jaw for c in self.robot.sent if c.kind=="jaw"],
                         [r for i,r in enumerate(self.plan.regs) if i and r!=self.plan.regs[i-1]])

    def test_full_sequence(self):
        self.finish_plan()
        self.assertEqual(self.robot.jaw, self.plan.regs[-1])

    def test_no_live_adapter(self):
        with self.assertRaisesRegex(ClearanceError, "simulation only"):
            PlanStream(self.reference, object.__new__(Cabinet))

    def test_offline_output(self):
        with TemporaryDirectory() as path, patch.object(Cabinet, "__init__", side_effect=AssertionError):
            report = play(self.reference, Path(path))
            self.assertEqual(report["hardware_commands"], 0)
            self.assertFalse(report["writes_enabled"])
            self.assertEqual(report["frames"], len(self.plan.regs))
            self.assertEqual(report["simulated_stops"], 1)

    def test_cancel(self):
        with TemporaryDirectory() as path:
            (Path(path)/"stop.request").touch()
            with self.assertRaises(InterruptedError):
                play(self.reference, Path(path))
            self.assertFalse((Path(path)/"result.json").exists())

    def test_no_resume(self):
        self.loop.tick()
        self.loop.close()
        self.loop.close()
        with self.assertRaisesRegex(ClearanceError, "playback ended"):
            self.loop.tick()
        self.assertEqual(self.robot.stops, 1)

    def test_mismatch_before_seed(self):
        self.g.actual[0,1] += 29.94
        with self.assertRaisesRegex(ClearanceError, "plan start differs"):
            PlanStream(self.reference, self.robot)
        self.assertFalse(self.robot.sent)

    def test_scan_mismatch(self):
        with self.assertRaisesRegex(ClearanceError, "scan mismatch"):
            PlanStream(replace(self.reference, scan_ms=50), self.robot)

    def test_failed_ack_does_not_advance_or_retry(self):
        self.loop.tick()
        with patch.object(self.robot, "simulate", side_effect=TimeoutError) as send:
            with self.assertRaises(TimeoutError):
                self.loop.tick()
            with self.assertRaises(ClearanceError):
                self.loop.tick()
            send.assert_called_once()
        self.assertEqual((self.plan.index, self.robot.stops), (0, 1))

    def test_jaw_wait_does_not_consume_frame(self):
        while not self.robot.jaw_ticks:
            self.loop.tick()
        self.robot.jaw_ticks = 4
        self.loop.tick()
        before = self.plan.index
        self.assertFalse(self.loop.tick()["events"])
        self.assertEqual(self.plan.index, before)
        self.finish_plan()

    def test_contact_then_automatic_open(self):
        # Simulate contact partway through closing, then normal opening feedback.
        d = self.robot
        while d.command >= 600:
            self.loop.tick()
        read = d.read
        def contact():
            if d.command < 600:
                d.jaw_ticks = 0
                d.jaw = 600
                row = read()
                row["gripper"]["0x0201"] = 2
                return row
            return read()
        releases = []
        with patch.object(d, "read", contact):
            while not self.loop.closed:
                result = self.loop.tick()
                for event in result["events"]:
                    if event["kind"] == "jaw":
                        releases.append((result["phase"], event["jaw"]))
        self.assertEqual(releases[0][0], "open")
        self.assertGreater(releases[0][1], 600)
        self.assertEqual(d.jaw, self.plan.regs[-1])
        self.assertIsNone(self.g.held_at)

    def test_no_retreat_while_still_held(self):
        g = self.g
        g.held_at = g.jaw = 600
        g.command_reg = 590
        self.plan.index = next(i for i,s in enumerate(self.reference.samples) if s.phase=="retreat")
        with self.assertRaisesRegex(ClearanceError, "object still held"):
            self.plan.request(g, False)
        g.jaw_since, g.opening = 5, True
        self.assertIsNone(self.plan.request(g, False))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        StreamTests.path = Path(sys.argv.pop(1))
    unittest.main(verbosity=2)
