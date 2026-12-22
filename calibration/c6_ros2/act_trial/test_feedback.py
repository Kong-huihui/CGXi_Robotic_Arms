"""Offline tests. Run by arm.sh test in a network namespace."""
import json
import io
import os
import socket
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from pxr import Usd

from act_feedback import Trial
from temporal import PROFILE, LIMIT, Endpoint
from streaming import Stream
from g6_clearance import ClearanceError
from pico_guard import Guard, Request


class FeedbackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert [name for _, name in socket.if_nameindex()] == ["lo"]
        cls.job = Path(os.environ["OUT"]).parent
        cls.stage = Usd.Stage.Open("sim_ros2/flat_d455.usda")
        cls.ref, cls.status = json.loads((cls.job / "snapshot.json").read_text())

    def setUp(self):
        self.g = Trial(self.stage, self.ref, self.status, grasp=True)
        self.g.seq = 0
        self.g.just_jaw = False
        self.q = tuple(self.ref["q_deg"])
        self.row = dict(mode=100, moving=1, speed=self.status["speed"],
                        bus=self.status["bus"], q_deg=self.q,
                        tcp_mm_deg=self.g.tcp(self.g.origin).tolist())
        self.feed(995, 1, 0., 995)

    def feed(self, reg, state, t, command=346):
        row = dict(self.row, received=t, jaw_command=command,
                   gripper={"0x0200": 1, "0x0201": state, "0x0202": reg})
        self.g.feedback(row, running=True)

    def close(self):
        self.g.record_goal(Request("jaw", self.q, 346), 1)
        self.feed(352, 0, .05)
        self.feed(346, 1, .10)
        self.feed(346, 1, .15)
        self.feed(346, 1, .20)

    def test_delayed_contact_and_model_release(self):
        self.close()
        self.feed(346, 2, .25)
        self.assertTrue(self.g.late_contact)
        self.assertEqual(self.g.held_at, 346)
        self.assertIsNone(self.g.jaw_since)
        self.feed(346, 2, .30)
        self.assertFalse(self.g.late_contact)
        # No coordinates or phase are provided to the gripper controller.
        d = SimpleNamespace(cached_at=None)
        action = np.array([*self.q, 80.])
        cmd = self.g.target(action, d)
        self.assertEqual((cmd.kind, cmd.jaw), ("jaw", self.g.curve.register(80.)))
        self.g.claim(cmd)
        self.g.accepted(cmd, 2)
        self.feed(352, 0, .35, cmd.jaw)
        self.feed(cmd.jaw, 1, .45, cmd.jaw)
        self.assertIsNone(self.g.held_at)
        self.feed(cmd.jaw, 2, .50, cmd.jaw)
        self.assertEqual(self.g.held_at, cmd.jaw)

    def test_ordinary_contact_and_drop(self):
        self.g.record_goal(Request("jaw", self.q, 346), 1)
        self.feed(352, 2, .05)
        self.assertFalse(self.g.late_contact)
        self.assertEqual(self.g.held_at, 352)
        self.feed(352, 3, .10)
        self.assertTrue(self.g.dropped)

    def test_delayed_contact_is_observation_only(self):
        self.close()
        self.feed(346, 2, .25)
        self.feed(346, 3, .30)
        self.assertTrue(self.g.dropped)

    def test_repeated_samples_do_not_extend_close(self):
        self.close()
        self.feed(346, 1, .29)
        self.feed(346, 2, .35)
        self.assertEqual(self.g.held_at, 346)

    def test_opening_invalidates_close(self):
        self.close()
        self.g.record_goal(Request("jaw", self.q, 410), 2)
        self.feed(346, 2, .25, 410)
        self.assertEqual(self.g.held_at, 346)
        self.assertEqual(self.g.jaw_since, 2)
        self.feed(410, 1, .30, 410)
        self.assertIsNone(self.g.jaw_since)

    def test_negative_motion_on_open_is_rejected(self):
        self.close()
        self.g.record_goal(Request("jaw", self.q, 410), 2)
        self.feed(375, 0, .25, 410)
        with self.assertRaisesRegex(ClearanceError, "unexpected jaw reversal"):
            self.feed(370, 0, .30, 410)

    def test_drop_does_not_acknowledge_pending_close(self):
        self.g.record_goal(Request("jaw", self.q, 346), 1)
        self.feed(500, 0, .05)
        self.feed(500, 3, .10)
        self.assertEqual(self.g.jaw_since, 1)
        device = SimpleNamespace(cached_at=None)
        cmd = self.g.target(np.array([*self.q, 80.]), device)
        self.assertEqual(cmd.kind, "arm")
        with self.assertRaisesRegex(ClearanceError, "unexpected jaw reversal"):
            self.feed(510, 3, .15)

    def test_contact_during_open_does_not_acknowledge_write(self):
        self.g.record_goal(Request("jaw", self.q, 346), 1)
        self.feed(352, 2, .05)
        self.g.record_goal(Request("jaw", self.q, 410), 2)
        self.feed(352, 2, .10, 410)
        self.assertEqual(self.g.jaw_since, 2)
        self.feed(410, 1, .15, 410)
        self.assertIsNone(self.g.jaw_since)

    def test_encoder_mismatch(self):
        self.close()
        self.feed(347, 2, .25)
        self.assertEqual(self.g.held_at, 347)

    def test_foreign_target(self):
        self.close()
        with self.assertRaisesRegex(ClearanceError, "cabinet jaw target changed"):
            self.feed(346, 2, .25, 347)

    def test_no_close(self):
        self.feed(995, 2, .05, 995)
        self.assertEqual(self.g.held_at, 995)

    def test_read_only_window(self):
        import arm
        points = np.array([[*self.q, 145.]] * 40)
        origin = self.g.actual.copy()
        with patch.object(self.g.models[0], "segment", wraps=self.g.models[0].segment) as segment:
            arm.check_segments(self.g, points)
            self.assertEqual(segment.call_count, 40)
        np.testing.assert_array_equal(self.g.actual, origin)
        self.assertIsNone(self.g.candidate)
        self.assertIsNone(self.g.submitted)

    def test_reuse_readers_through_first_action(self):
        """Network-isolated mock. Only the controller created after preview may submit."""
        from contextlib import nullcontext
        import hashlib
        import struct
        import time
        import arm

        ref, cabinet = self.ref, self.status
        class Reader(arm.Mock):
            def __init__(self, stage, *, grasp=False):
                super().__init__(stage)
                self.record, self.status = ref, cabinet
                self.q = np.array(ref["q_deg"])
                self.jaw = self.command = 995
                self.cached_at = None
                self.guard = Guard(stage, ref, cabinet, grasp=grasp)

            def sample_bus(self):
                pass  # Mock.read includes the fully populated bus.

        class Writer(Reader):
            def verify_halt(self, *, after_drop):
                super().verify_halt()

        with TemporaryDirectory() as folder:
            job = Path(folder)
            ipc = job/"ipc"
            for path in (job/"move", job/"check", ipc):
                path.mkdir()
            (job/"snapshot.json").write_text(json.dumps([ref, cabinet]))
            request = dict(mode="move", profile=PROFILE, step_limit=LIMIT)
            path = job/"request.json"
            path.write_text(json.dumps(request))
            for name in ("verified", "launch.verified"):
                (job/name).write_text(hashlib.sha256(path.read_bytes()).hexdigest()+"  "+str(path)+"\n")
            (ipc/"ready").write_text(json.dumps(dict(epoch=109,chunk=40,profile=PROFILE,pid=os.getpid())))
            reader = Reader(self.stage)
            pair = SimpleNamespace(device=reader, index=0)
            calls = []

            def frame(index, deadline, *, streaming):
                self.assertEqual(index, pair.index)
                calls.append(type(pair.device))
                pair.index += 1
                t = time.monotonic()
                for camera in ("beam", "right_wrist"):
                    (ipc/(camera+".rgb")).write_bytes(struct.pack("<Qdd",index,t,t))
                return dict(pair.device.read(), received=t)

            pair.frame = frame
            path = [[*self.q,145.]]*40
            reply = dict(actions=path,action=path[0],remaining=1.)
            with patch.multiple(arm,job=job,out=job/"move",ipc=ipc,ReadOnly=Reader,Cabinet=Writer), \
                 patch.object(arm.ParallelPair,"open_readonly",return_value=nullcontext(pair)), \
                 patch.object(Stream,"_predict",return_value=reply):
                arm.live(self.stage,"move",())
            self.assertEqual(calls[:9], [Reader]*9)
            self.assertTrue(all(c is Writer for c in calls[9:]))
            self.assertEqual(reader.sent, [])
            self.assertEqual((len(pair.device.sent),pair.device.stops), (14,1))
            self.assertEqual(json.loads((job/"check/passed.json").read_text())["frames"],9)

    def test_rate_fault_references(self):
        for ref in ("measured", "last_goal"):
            with self.subTest(ref=ref):
                self.g.actual = self.g.origin.copy()
                self.g.last_goal = self.g.origin.copy()
                point = self.g.actual if ref == "measured" else self.g.last_goal
                point[0,0] -= 10.
                with self.assertRaisesRegex(ClearanceError, "joint rate"):
                    self.g.arm(np.array(self.q))
                self.assertEqual(self.g.rate_fault["axes"], [1])
                self.assertEqual(self.g.rate_fault["reference"], ref)
                self.assertIsNone(self.g.candidate)
                self.assertIsNone(self.g.submitted)

    def test_state3_does_not_stop_act(self):
        import arm
        with TemporaryDirectory() as folder:
                job = Path(folder)
                (job / "snapshot.json").write_text(json.dumps([self.ref,self.status]))
                (job / "preview.json").write_text(json.dumps({"actions": [[*self.q, 145.]] * 40}))
                (job / "request.json").write_text(json.dumps(dict(profile=PROFILE,step_limit=LIMIT)))
                d = arm.Mock(self.stage)
                original = d.read

                def feedback():
                    row = original()
                    if d.active and len(d.sent) == 3:
                        row["gripper"]["0x0201"] = 3
                    return row

                with patch.multiple(arm, job=job, out=job, Mock=lambda stage: d), \
                        patch.object(d, "read", feedback):
                    arm.run(self.stage, "mock", None)
                self.assertEqual((len(d.sent), d.stops, d.active), (53, 1, False))
                self.assertFalse((job / "fault.json").exists())

    def test_temporal_ipc(self):
        with TemporaryDirectory() as folder:
            ipc = Path(folder)
            log = io.StringIO()
            stream = Stream(ipc, "test", log)
            t = [100.]
            def respond():
                req = ipc / "request"
                if req.exists():
                    obs = json.loads(req.read_text())
                    req.unlink()
                    i = int(obs["token"].split("-")[-1])
                    self.assertEqual(obs["after_frames"], [i-1]*2)
                    raw = [[*self.q, 145.-.1*(i+k)] for k in range(40)]
                    # Distinguish the ensemble output from the newest forecast.
                    chosen = [*self.q, 145.-.2*i]
                    reply = dict(token=obs["token"], actions=raw, action=chosen, epoch=109,
                                 frames=[i,i], t=t*2, received=t*2, done=t[0], remaining=53-i)
                    (ipc/"response").write_text(json.dumps(reply))
            with patch("streaming.time.monotonic", side_effect=lambda: t[0]):
                for i in range(53):
                    for _ in range(2):  # Same index after an AG-105 write.
                        row = {"received":t[0]}
                        action = stream.sample(i, row, self.g, lambda: None, respond)
                        self.assertAlmostEqual(action[6], 145.-.2*i)
                        self.assertEqual(row["ensemble_count"], min(i+1,40))
                        t[0] += .05
            self.assertEqual(stream.plan.stop,53)
            self.assertEqual([json.loads(s)["applied_at"] for s in log.getvalue().splitlines()],
                             list(range(53)))
            with self.assertRaisesRegex(ClearanceError, "invalid ACT index"):
                stream.sample(53, row, self.g, lambda:None, respond)

    def test_bad_predictions(self):
        raw = np.array([[*self.q,145.]]*40)
        base = dict(actions=raw.tolist(), action=raw[0].tolist(), remaining=64.)
        for change in [dict(action=[0]*7), dict(actions=[]), dict(action=[0]),
                       dict(remaining=float("inf")), dict(action=[float("nan")]*7)]:
            with self.subTest(change=change):
                stream = Stream(None, "test", io.StringIO())
                with patch.object(stream, "_predict", return_value={**base, **change}):
                    with self.assertRaises((ValueError, ClearanceError)):
                        stream.sample(0, {"received":0.}, self.g, lambda:None, lambda:None)
                self.assertEqual(stream.step,-1)

    def test_endpoint(self):
        p = Endpoint()
        for i in range(840):
            p.observe(i, 64.)
        p.observe(840, 5.03)
        p.observe(841, 1.)
        self.assertEqual((p.stop, p.predicted_end), (845,845))
        with self.assertRaises(ValueError):
            p.observe(845, 0.)
        p = Endpoint()
        p.observe(995, 14.)
        self.assertEqual((p.stop, p.predicted_end), (1000,None))

    def test_log_if_supplied(self):
        path = self.job / "replay"
        if not path.is_dir():
            self.skipTest("No recorded delayed-contact trace in this job")
        ref, status = json.loads((path / "snapshot.json").read_text())
        events = [json.loads(line) for line in (path / "trace.jsonl").read_text().splitlines()]
        fault = json.loads((path / "fault.json").read_text())
        self.assertEqual(fault["error"], "unexpected gripper contact")
        for cls in (Guard, Trial):
            g = cls(self.stage, ref, status, grasp=True)
            for i, row in enumerate(events):
                g.feedback(row, running=row["mode"] != 103)
                if row["kind"] != "wait_start":
                    g.record_goal(Request(row["kind"], tuple(row["target"]), row["reg"]), i)
            if cls is Guard:
                with self.assertRaisesRegex(ClearanceError, "unexpected gripper contact"):
                    g.feedback(fault["row"], running=True)
            else:
                arrival = g.closed_at
                g.feedback(fault["row"], running=True)
                self.assertTrue(g.late_contact)
                self.assertEqual(g.held_at, g.command_reg)
                print("Replay:", len(events) + 1, "samples, delay ms",
                      round((g.sample_time - arrival) * 1000, 2), "held", g.held_at)


if __name__ == "__main__":
    unittest.main(verbosity=2)
