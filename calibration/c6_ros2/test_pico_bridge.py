"""Run with ./calibration/c6_ros2/pico.sh test, in a network namespace without a C6."""
import ctypes as ct
from copy import deepcopy
import socket
import os
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock as Stub, patch

import numpy as np
from pxr import Usd
from scipy.spatial.transform import Rotation

from clearance import SCENE
from g6_clearance import ClearanceError
from pico_bridge import PanelStop, Receiver, Replay, Session, TICK, demonstration, diagnostic
from pico_device import Cabinet, DATA, Mock, ReadOnly
from pico_stream import PathAction, packet
from pico_guard import Guard, Request
from pico_settings import Settings
from parallel_feedback import ParallelPair, merge, snapshot
from sim_ros2.pico_input import decode


class Pair:
    """A deterministic ROS time source. The CLI demo also exercises real rclpy."""
    def __init__(self, device):
        self.device = device
        self.now = 1.
        self.read_delay = .017
        self.fault = {}

    def frame(self, index, deadline, *, target):
        assert not target
        start = self.now
        result = self.device.read()
        self.now += self.read_delay
        result.update(index=index, started=start, received=self.now)
        result.update(self.fault)
        return result


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stage = Usd.Stage.Open(str(SCENE))

    def setUp(self):
        self.robot = Mock(self.stage)
        self.g = self.robot.guard
        self.pair = Pair(self.robot)
        self.clip = Replay(list(demonstration()))
        self.runloop = Session(self.robot, self.clip, clock=lambda: self.pair.now)

    def tick(self):
        self.pair.now = 1+self.runloop.index*.05
        return self.runloop.tick(self.pair, self.pair.now)

    def until(self, kind):
        for _ in range(100):
            result = self.tick()
            if result["kind"] == kind:
                return
        self.fail("command not found")

    def blocked(self, text):
        with self.assertRaisesRegex((ValueError, RuntimeError, TimeoutError), text):
            self.tick()
        count = len(self.robot.sent)
        with self.assertRaisesRegex(ClearanceError, "already blocked"):
            self.tick()
        self.assertEqual(count, len(self.robot.sent))

    def test_offline_environment(self):
        self.assertEqual([name for _, name in socket.if_nameindex()], ["lo"])
        self.assertFalse(hasattr(ReadOnly, "submit"))
        self.assertFalse(hasattr(ReadOnly, "stop"))

    def test_parallel_reply_matches_one_cycle_only(self):
        row = {"index": 12, "mode": 103}
        reply = dict(seq=4, tool_start=1.001, bus_requested=1.002, bus_received=1.003,
                     bus_sampled=.94, tool_end=1.019)
        for change in (dict(seq=3), dict(tool_start=.999), dict(tool_end=1.1),
                       dict(bus_received=1.), dict(bus_sampled=.7), dict(mode=100)):
            with self.subTest(change=change), self.assertRaises(ClearanceError):
                merge(row, dict(reply, **change), 4, 1., 1.03)
        self.assertEqual(row, {"index": 12, "mode": 103})
        merge(row, reply, 4, 1., 1.03)
        with self.assertRaises(ClearanceError):
            merge(row, reply, 4, 1., 1.03)

    def test_parallel_velocity_uses_arm_time_and_snapshot_sets_time(self):
        self.g.rmpflow = Stub()
        self.robot.sample_bus = Stub()
        with patch("parallel_feedback.time.monotonic", return_value=1.0):
            snapshot(self.robot)
        self.assertEqual(self.g.feedback_time, 1.)
        self.robot.active = True
        self.robot.q[0] += .05
        row = dict(self.robot.read(), arm_received=1.05, received=1.06)
        self.g.feedback(row, running=True)
        self.assertAlmostEqual(self.g.velocity[0], 1.)

    def split_pair(self):
        # Preserve the real join, command guard and stop handling. Only the
        # ROS transport, monotonic clock and controller endpoints are stubs.
        d = self.sdk_adapter()
        pair = object.__new__(ParallelPair)
        pair.device, pair.failed, pair.seq = d, False, 0
        pair.process, pair.tool, pair._wait = Stub(), Stub(), Stub()
        self.robot.refresh_bus = d.refresh_bus
        self.addCleanup(patch.stopall)
        patch("parallel_feedback.time.monotonic", new=lambda: self.pair.now).start()
        patch("pico_device.gripper_bus", return_value=d.status["bus"]).start()

        def primary(index, deadline, *, target):
            row = self.pair.frame(index, deadline, target=target)
            t = row["started"]
            cache = pair.tool.call_async.call_args.args[0].data
            reply = dict(seq=pair.seq, tool_start=t, bus_requested=t, bus_received=t+.002,
                         tool_end=t+.012, bus_cached=cache, bus_sampled=t-.04 if cache else t+.002)
            for key in ("bus", "gripper", "jaw_command"):
                reply[key] = row.pop(key)
            result = pair.tool.call_async.return_value.result.return_value
            result.success, result.message = True, json.dumps(reply)
            return row

        patch("link.Pair.frame", side_effect=primary).start()
        return pair

    def test_split_feedback_and_single_writer(self):
        pair = self.split_pair()
        rows = []
        for k in range(45):
            self.pair.now = 1. + k*.050
            rows.append(self.runloop.tick(pair, self.pair.now))
        self.assertEqual([r["tool_seq"] for r in rows], list(range(45)))
        self.assertTrue(all(r["overlap_ms"] > 0 for r in rows))
        self.assertFalse(rows[7]["bus_cached"])
        self.assertFalse(rows[8]["bus_cached"])
        self.assertTrue(rows[9]["bus_cached"])
        self.assertFalse(rows[44]["bus_cached"])
        self.assertEqual(pair.device.sdk.cr_set_int16RegValue.call_count, 1)
        self.assertEqual(self.robot.stops, 1)

    def test_lost_tool_worker_stops_without_retry(self):
        self.until("arm")
        sent = list(self.robot.sent)
        pair = self.split_pair()
        pair.process.is_alive.return_value = False
        self.robot.stop = Stub()
        self.robot.verify_halt = Stub()
        with self.assertRaisesRegex(ClearanceError, "parallel feedback unavailable"):
            self.runloop.tick(pair, self.pair.now)
        self.robot.stop.assert_called_once()
        self.robot.verify_halt.assert_called_once()
        self.assertEqual(self.robot.sent, sent)
        pair.tool.call_async.assert_not_called()

    def test_late_tool_reply_blocks_the_pair(self):
        pair = self.split_pair()
        pair._wait.side_effect = TimeoutError("tool timeout")
        with self.assertRaises(TimeoutError):
            pair.frame(0, None)
        with self.assertRaisesRegex(ClearanceError, "parallel feedback unavailable"):
            pair.frame(1, None)
        pair.tool.call_async.assert_called_once()
        pair.device.sdk.cr_path_download.assert_not_called()

    def test_panel_stop_while_waiting_for_headset(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
                os.environ, PICO_C6_PANEL_PID=str(os.getpid())):
            folder = Path(tmp)
            (folder/"stop.request").touch()
            with self.assertRaises(PanelStop):
                Receiver(folder).ready()
            self.assertFalse(self.robot.sent)

    def test_panel_stop_and_lost_owner_finish_stream(self):
        self.until("arm")
        sent = list(self.robot.sent)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
                os.environ, PICO_C6_PANEL_PID=str(os.getpid())):
            source = self.runloop.source = Receiver(Path(tmp))
            with patch("pico_bridge.os.kill", side_effect=ProcessLookupError):
                with self.assertRaises(PanelStop):
                    source.check()
            (Path(tmp)/"stop.request").touch()
            with self.assertRaises(PanelStop):
                self.tick()
        self.runloop.finish()
        self.assertEqual(self.robot.stops, 1)
        self.assertEqual(self.robot.sent, sent)

    def test_stream_and_jaw(self):
        rows = [self.tick() for _ in self.clip.rows]
        self.assertEqual((PathAction.STOP, PathAction.START, PathAction.PAUSE), (0, 1, 2))
        self.assertEqual(self.runloop.actions,
                         [dict(index=7, operation="stream_seed", runControl=2),
                          dict(index=44, runControl=0),
                          dict(index=63, operation="stream_seed", runControl=2),
                          dict(index=111, runControl=0)])
        self.assertTrue(all(x["kind"] == "arm" for x in rows[8:25]))
        self.assertFalse(any(x["intent"] for x in rows[44:62]))
        self.assertEqual(self.runloop.counts["arm"], 83)
        self.assertEqual(self.runloop.counts["jaw"], 4)
        self.assertTrue(all(x["kind"] == "jaw" and x["intent"]["kind"] == "arm"
                            for x in rows if x["kind"] == "jaw"))
        self.assertTrue(all(x["jaw_intent"]["kind"] == "jaw"
                            for x in rows if x["kind"] == "jaw"))
        self.assertAlmostEqual(rows[43]["tip_from_start_mm"][2], 40., delta=.002)
        self.assertEqual(self.robot.jaw, 0)
        self.assertEqual(self.robot.stops, 2)

    def test_scripted_small_passthrough_trial(self):
        self.clip = self.runloop.source = Replay(list(diagnostic()))
        rows = [self.tick() for _ in self.clip.rows]
        self.assertEqual(self.runloop.counts["start"], 1)
        self.assertGreater(self.runloop.counts["arm"], 30)
        self.assertEqual(self.runloop.counts["jaw"], 0)
        self.assertEqual(self.robot.stops, 1)
        self.assertGreater(self.runloop.peak_tip, .45)
        self.assertLess(self.runloop.peak_tip, .6)

    def test_busy_queue_before_start(self):
        self.robot.idle = Stub(side_effect=ClearanceError("queue busy"))
        for _ in range(6):
            self.tick()
        self.blocked("queue busy")
        self.assertFalse(self.robot.sent)

    def test_no_local_one_degree_per_second_limit(self):
        for _ in range(12):
            row = self.tick()
        delta = np.max(abs(np.subtract(row["intent"]["joints"], row["q_deg"])))
        self.assertGreater(delta, .1)
        self.assertFalse(hasattr(self.g, "speed"))

    def test_cabinet_override_does_not_interrupt_follow(self):
        Guard(self.stage, self.robot.record, dict(self.robot.status, speed=30))
        self.pair.fault["speed"] = 30
        self.until("arm")
        self.assertFalse(self.runloop.closed)

    def test_cabinet_override_does_not_rescale_arm_step(self):
        q = self.g.last_goal[0, :6]
        pos, rot, _ = self.g.motion.tool(0, q)
        goal = pos + [0., 0., .06]
        full = self.g.arm_step(goal, rot)
        self.assertGreater(np.max(abs(full-q)), 1.35)
        for speed in (1, 15, 100):
            with self.subTest(speed=speed):
                self.g.feedback(dict(self.robot.read(), speed=speed), running=False)
                np.testing.assert_allclose(self.g.arm_step(goal, rot), full, atol=1e-10, rtol=0)

    def test_shadow_no_writes(self):
        self.runloop.shadow = True
        for _ in self.clip.rows:
            self.tick()
        self.assertGreater(self.runloop.counts["preview"], 0)
        self.assertEqual((len(self.robot.sent), self.robot.stops), (0, 0))

    def test_rmpflow_seed_and_fixed_jaw(self):
        self.g.settings = Settings(100, 100, 20)
        with tempfile.TemporaryDirectory() as tmp:
            self.g.enable_rmpflow(Path(tmp)/"solver.log")
            try:
                q0 = self.robot.q.copy()
                p0, r0, _ = self.g.motion.tool(0, q0)
                for k, row in enumerate(self.clip.rows[:40]):
                    row[4] = float(k % 2)
                    row[5][:] = [0., .0005*max(0,k-10), 0.,
                                 *Rotation.from_euler("y", .1*max(0,k-10), degrees=True).as_quat().tolist()]
                    self.tick()
                self.runloop.finish()
                self.assertEqual(self.robot.sent[0].kind, "start")
                np.testing.assert_allclose(self.robot.sent[0].joints, q0)
                self.assertEqual(self.runloop.counts["jaw"], 0)
                self.assertEqual(self.robot.stops, 1)
                p, r, _ = self.g.motion.tool(0, self.robot.q)
                self.assertGreater(np.linalg.norm(p-p0), .005)
                self.assertGreater((r*r0.inv()).magnitude(), np.radians(1.))
            finally:
                self.g.rmpflow.close()

    def tuned_pico(self):
        self.g.settings = Settings(100, 100, 20, True, -9.19, 8.99)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)/"solver.log"
        self.g.enable_rmpflow(path, teleop=True)
        self.addCleanup(self.g.rmpflow.close)
        self.assertIn("RMP_TUNING pico", path.read_text())
        self.assertFalse(self.g.fixed_jaw)

    def test_tuned_pico_trigger_and_arm(self):
        self.tuned_pico()
        rows = [self.tick() for _ in self.clip.rows]
        self.assertEqual(self.runloop.counts["jaw"], 4)
        self.assertEqual(self.runloop.counts["arm"], 83)
        self.assertEqual(self.robot.stops, 2)
        for row in rows:
            if row["jaw_intent"]:
                self.assertEqual(row["intent"]["kind"], "arm")
                self.assertEqual(row["jaw_intent"]["jaw"], self.g.curve.register(row["trigger_mm"]))
        self.assertEqual(self.robot.jaw, 0)
        self.assertLess(rows[12]["tracking"]["target_mm"][2], rows[12]["tracking"]["raw_mm"][2])
        self.assertAlmostEqual(rows[63]["tracking"]["target_mm"][2], 0.)

    def test_regrip_drops_unfinished_motion_and_keeps_trigger(self):
        self.tuned_pico()
        # Release while still chasing a moving target. Move the controller
        # freely, then hold a different position and orientation on pickup.
        neutral = [.21, -.25, .09, *Rotation.from_euler('z', 55., degrees=True).as_quat().tolist()]
        for i, frame in enumerate(self.clip.rows):
            frame[3] = float(6 <= i < 20 or i >= 28)
            frame[4] = 1. if i < 50 else .85
            if i >= 20:
                frame[5] = list(neutral)
        for _ in range(20):
            row = self.tick()
        self.assertGreater(row["tracking"]["distance_mm"], 10.)
        self.assertEqual(self.tick()["kind"], "stop")
        self.assertIsNone(self.g.controls.smoother.stamp)
        self.assertIsNone(self.g.rmpflow.last_q)
        self.assertIsNone(self.g.motion.anchors[0])
        self.robot.q[0] += .18  # settling displacement after the stop request
        settled = self.robot.q.copy()
        self.until("start")
        np.testing.assert_array_equal(self.robot.sent[-1].joints, settled)
        with patch.object(self.g.rmpflow, "plan", side_effect=AssertionError("old motion")):
            for _ in range(70):
                row = self.tick()
                np.testing.assert_array_equal(row["intent"]["joints"], settled)
                self.assertLess(row["tracking"]["distance_mm"], 1e-9)
        self.assertEqual(self.runloop.counts["jaw"], 1)
        self.clip.rows[self.runloop.index][5][1] += .0001
        with patch.object(self.g.rmpflow, "plan", wraps=self.g.rmpflow.plan) as plan:
            row = self.tick()
            np.testing.assert_array_equal(plan.call_args.kwargs["velocity"], np.zeros(6))
            self.assertGreater(row["tracking"]["target_mm"][2], .01)
            self.tick()
            self.assertEqual(plan.call_count, 2)

    def test_tuned_pico_filter_uses_every_xr_frame(self):
        self.tuned_pico()
        from sim_ros2.pico_smoothing import PoseSmoother
        smooth = PoseSmoother()
        frames = []
        for k in range(8):
            pose = [k*.005, 0., 0., *Rotation.from_euler("y", k, degrees=True).as_quat().tolist()]
            frames.append([(k+1)*11000000]*2+[True, float(k>0), k/10, pose, 0.])
            if k:
                expected = smooth.update(frames[-1][1], pose)
        ctl = self.g.controls
        ctl.feed(frames, frames[-1][0], 0., False, cycle_input=True)
        np.testing.assert_allclose(ctl.pose, expected)
        self.assertEqual(ctl.last[5], pose)
        self.assertEqual(ctl.clutch.trigger, .7)
        self.assertLess(np.linalg.norm(ctl.turn), np.radians(6.))

    def test_tuned_pico_grasp_and_deliberate_release(self):
        self.grasp_setup(held=False)
        self.tuned_pico()
        self.until("arm")
        self.clip.rows[self.runloop.index][4] = 1.
        self.assertEqual(self.tick()["jaw_intent"]["jaw"], 0)
        self.robot.jaw_ticks = 0
        self.robot.jaw = 263
        self.pair.fault["gripper"] = {"0x0200":1, "0x0201":2, "0x0202":263}
        for trigger in (0., .5, 0., 1., .8):
            self.clip.rows[self.runloop.index][4] = trigger
            self.assertEqual(self.tick()["kind"], "arm")
        self.assertEqual(self.runloop.counts["jaw"], 1)
        self.assertEqual(self.tick()["jaw_intent"]["jaw"], 995)
        self.pair.fault.clear()
        self.tick()
        self.assertFalse(self.tick()["held"])

    def test_tuned_pico_shadow_never_writes(self):
        self.tuned_pico()
        self.runloop.shadow = True
        rows = [self.tick() for _ in self.clip.rows]
        self.assertTrue(any(r["jaw_intent"] for r in rows))
        self.assertEqual(self.robot.sent, [])

    def test_rmpflow_neutral_drift_rejected(self):
        with patch("sim_ros2.official.adapter.Planner") as planner:
            planner.return_value.plan.return_value = self.robot.q + .8
            with self.assertRaisesRegex(ClearanceError, "neutral drift"):
                self.g.enable_rmpflow(None)
            self.assertIsNone(self.g.rmpflow)
            planner.return_value.close.assert_called_once()
            self.assertFalse(self.robot.sent)

    def test_discard_input_before_cabinet_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder/"buttons.jsonl"
            path.write_text(json.dumps(self.clip.rows[0])+"\n")
            source = Receiver(folder)
            source.ready()
            with source.source:
                stamps = iter([6*TICK, 7*TICK])
                def append():
                    stamp = next(stamps)
                    if stamp != 6*TICK:
                        return stamp
                    with path.open("a") as f:
                        f.write(json.dumps(self.clip.rows[6]+[0.])+"\n")
                    return stamp
                with patch("pico_bridge.time.monotonic_ns", side_effect=append):
                    source.synchronize()
                rows, _ = source.sample(0)
                self.assertEqual(rows, [self.clip.rows[6]+[0.]])
                self.g.controls.feed(rows, 7*TICK, self.g.width, False)
                self.assertEqual(self.g.controls.clutch.mode, "RELEASE")
                (folder/"receiver.fatal").touch()
                with self.assertRaisesRegex(RuntimeError, "receiver stopped"):
                    source.sample(1)

    def test_arm_and_jaw_follow_without_matching(self):
        for frame in self.clip.rows:
            frame[3] = 1.
            frame[4] = 0.
        for _ in range(8):
            self.tick()
        self.clip.rows[8][3] = 0.
        for _ in range(12):
            self.tick()
        self.assertEqual(self.g.controls.clutch.mode, "FOLLOW")
        self.assertTrue(self.robot.sent)
        self.assertTrue(any(c.kind == "jaw" for c in self.robot.sent))

    def test_jaw_and_arm_use_same_input_cycle(self):
        self.until("jaw")
        self.assertEqual([c.kind for c in self.robot.sent[-2:]], ["jaw", "arm"])

    def test_vertical_motion_and_quaternion_sign(self):
        for _ in range(12):
            self.tick()
        p = self.g.motion.tool(0, self.robot.sent[-1].joints)[0]
        self.assertGreater(p[2], self.g.start[0][2])
        self.assertLess(np.linalg.norm(p[:2]-self.g.start[0][:2]), .00001)
        self.clip.rows[self.runloop.index][5][-1] = -1.
        self.tick()

    def test_settings_apply_to_hand_mapping_and_actual_goal(self):
        self.g.settings = Settings(25, 10, 20)
        self.until("arm")
        pos, rot, _ = self.g.motion.tool(0, self.robot.q)
        frame = self.clip.rows[self.runloop.index]
        frame[5] = [.004, .008, -.012, *Rotation.from_euler("x", 5., degrees=True).as_quat().tolist()]
        row = self.tick()
        np.testing.assert_allclose(row["hand_delta"]["xyz_mm"], [1.,3.,2.])
        self.assertAlmostEqual(row["hand_delta"]["angle_deg"], .5)
        p, r = self.g.hand_target()
        np.testing.assert_allclose((p-pos)*1000, [1.,3.,2.], atol=1e-6)
        self.assertAlmostEqual(np.degrees((r*rot.inv()).magnitude()), .5)

    def test_oblique_table_translation_is_linear_and_independent_of_head(self):
        self.g.settings = Settings(50, 5, 20, True, -9.19, 8.99)
        for row in self.clip.rows:
            row.append(1.2)
        self.until("arm")
        pos, rot, _ = self.g.motion.tool(0, self.robot.q)
        f, r = np.radians(self.g.settings.table_axes_deg)
        forward = np.array([np.sin(f), 0, -np.cos(f)])
        right = np.array([np.cos(r), 0, np.sin(r)])
        for x,y in [(0., 4.), (6., 4.), (6., 0.), (-2., -2.), (0., 0.)]:
            delta = (x*right + y*forward + [0., 2., 0.])/1000
            quat = Rotation.from_euler("x", 5., degrees=True).as_quat()
            self.clip.rows[self.runloop.index][5] = [*delta.tolist(), *quat.tolist()]
            row = self.tick()
            goal = np.array([x/2, y/2, 1.])
            np.testing.assert_allclose(row["hand_delta"]["xyz_mm"], goal, atol=1e-9)
            p, turn = self.g.hand_target()
            np.testing.assert_allclose((p-pos)*1000, goal, atol=1e-6)
            np.testing.assert_allclose(np.degrees((turn*rot.inv()).as_rotvec()),
                                       .25*np.array([np.cos(1.2), np.sin(1.2), 0.]), atol=1e-8)

    def test_low_rate_keeps_release_responsive(self):
        self.g.settings = Settings(50, 5, 5)
        self.clip.cycle_input = True
        self.runloop = Session(self.robot, self.clip, clock=lambda: self.pair.now)
        self.assertAlmostEqual(self.runloop.interval, .05)
        self.until("arm")
        for _ in range(3):
            self.assertEqual(self.tick()["kind"], "feedback_only")
        self.assertEqual(self.tick()["kind"], "arm")
        self.clip.rows[self.runloop.index][3] = 0.
        self.assertEqual(self.tick()["kind"], "stop")
        self.assertEqual(self.robot.stops, 1)

    def test_rate_scales_step_without_larger_jump(self):
        q = self.g.last_goal[0,:6].copy()
        p, r, _ = self.g.motion.tool(0,q)
        for rate, bound in [(30, 6.), (20, 9.), (5, 9.)]:
            self.g.settings = Settings(50, 5, rate)
            step = self.g.arm_step(p+[0.,0.,.06], r)
            self.assertLessEqual(max(abs(step-q)), bound+1e-9)
            self.assertGreater(max(abs(step-q)), .1)

    def test_rotation(self):
        for i, frame in enumerate(self.clip.rows):
            angle = np.deg2rad(10.) if i > 10 else 0.
            frame[5] = [0.,0.,0.,0.,float(np.sin(angle)),0.,float(np.cos(angle))]
        for _ in range(12):
            self.tick()
        p, r, _ = self.g.motion.tool(0, self.robot.sent[-1].joints)
        self.assertLess(np.linalg.norm(p-self.g.start[0]), .00001)
        self.assertGreater((r*self.g.start[1].inv()).magnitude(), 0.)
        self.assertAlmostEqual(self.g.hand_delta()["angle_deg"], 1.)

    def test_half_translation_interpolates_without_lateral_drift(self):
        for i, frame in enumerate(self.clip.rows):
            frame[4] = 1.  # Keep the trigger closed throughout the longer move.
            frame[5][1] = .05 if i == 11 else .1 if i > 11 else 0.
        for _ in range(12):
            self.tick()
        np.testing.assert_allclose(self.g.hand_delta()["xyz_mm"], [0., 0., 25.])
        previous = self.robot.q.copy()
        heights = []
        for _ in range(27):
            row = self.tick()
            np.testing.assert_allclose(row["hand_delta"]["xyz_mm"], [0., 0., 50.])
            self.assertLessEqual(max(abs(self.robot.q-previous)), 9.+1e-9)
            previous = self.robot.q.copy()
            tip = self.g.motion.tool(0, previous)[0]
            delta = (tip-self.g.start[0])*1000
            np.testing.assert_allclose(delta[:2], [0., 0.], atol=.002)
            heights.append(delta[2])
        self.assertLess(heights[0], 50.)
        self.assertGreaterEqual(min(np.diff(heights)), -.002)
        self.assertAlmostEqual(heights[-1], 50., delta=.002)
        self.assertEqual(self.robot.sent[-1].jaw, 0)

    def test_interpolate_before_ik_near_wrist_singularity(self):
        # reset-009, last acknowledged point and a hand sample 54 ms later.
        previous = np.array([92.497828, -32.498334, 122.433205, 280.259121, -4.806019, -95.829171])
        self.g.actual[0, :6] = self.g.last_goal[0, :6] = previous
        motion = self.g.motion
        origin, attitude, _ = motion.tool(0, previous)
        shift = np.array([-.04964319, .02475240, .02942605])
        turn = np.array([.00406383, -.00629169, .00707514])
        goal = origin + shift, Rotation.from_rotvec(turn)*attitude
        with self.assertRaisesRegex(ClearanceError, "singular arm pose"):
            motion.solve(0, previous, *goal)
        with patch.object(motion, "solve", wraps=motion.solve) as solve:
            q = self.g.arm_step(*goal)
        for call in solve.call_args_list:
            self.assertLess(np.linalg.norm(call.args[2]-origin), np.linalg.norm(shift))
        self.assertLessEqual(max(abs(q-previous)), 9.+1e-9)
        p, r, _ = motion.tool(0, q)
        fraction = (p-origin) @ shift / (shift @ shift)
        self.assertGreater(fraction, 0.)
        self.assertLess(fraction, 1.)
        np.testing.assert_allclose(p-origin, fraction*shift, atol=1e-6)
        np.testing.assert_allclose((r*attitude.inv()).as_rotvec(), fraction*turn, atol=1e-5)

    def test_local_singularity_still_blocks_step(self):
        q = self.g.last_goal[0, :6]
        q[4] = 0.
        self.g.actual[0, :6] = q
        p, r, _ = self.g.motion.tool(0, q)
        with self.assertRaisesRegex(ClearanceError, "singular arm pose"):
            self.g.arm_step(p+[.01, 0., 0.], r)

    def test_delayed_feedback_reversal_and_release(self):
        self.until("arm")
        self.pair.fault["speed"] = 10
        initial = self.robot.q.copy()
        i = self.runloop.index
        for k in range(i, i+5):
            self.clip.rows[k][5][1] = .08
            self.robot.q = initial.copy()  # ACKs arrive, encoder has not moved.
            self.tick()
            self.assertLessEqual(max(abs(self.robot.q-initial)), 9.+1e-9)
        self.assertGreater(max(abs(self.robot.q-initial)), .1)
        before = self.g.motion.tool(0, self.robot.q)[0][2]
        self.clip.rows[i+5][5][1] = -.04
        self.tick()
        self.assertLess(self.g.motion.tool(0, self.robot.q)[0][2], before)
        count = len(self.robot.sent)
        self.clip.rows[i+6][3] = 0.
        self.tick()
        self.assertEqual(len(self.robot.sent), count)
        self.assertEqual(self.robot.stops, 1)

    def lagging_wrist(self, lag=20.):
        self.until("arm")
        self.runloop.live = True
        previous = self.robot.q.copy()
        self.robot.q[5] -= lag
        return previous

    def test_step_from_encoder_when_previous_point_is_too_far(self):
        previous = self.lagging_wrist(10.)
        actual = self.robot.q.copy()
        row = self.tick()
        self.assertEqual(row["kind"], "arm")
        self.assertAlmostEqual(row["previous_goal_minus_actual_deg"][5], 10.)
        self.assertLessEqual(max(abs(self.robot.q-actual)), 9.+1e-9)
        self.assertLessEqual(max(abs(self.robot.q-previous)), 9.+1e-9)
        self.assertGreater(self.robot.q[5], actual[5])
        self.assertLess(self.robot.q[5], previous[5])
        self.assertEqual(self.robot.stops, 0)

    def test_replace_target_during_ik_and_turn_again_next_tick(self):
        self.until("arm")
        self.runloop.live = True
        initial = self.robot.q.copy()
        i = self.runloop.index
        self.clip.rows[i][5][1] = .08
        self.clip.rows[i+1][5][1] = .08
        original = self.g.plan
        original_sample = self.clip.sample
        def reverse_during_ik(**kwargs):
            cmd = original(**kwargs)
            self.g.plan = original
            burst = []
            for delta_ns, y in [(1, .04), (2, -.08)]:
                newer = deepcopy(self.g.controls.last)
                newer[0] += delta_ns
                newer[1] += delta_ns
                newer[5][1] = y
                burst.append(newer)
            def dispatch(_):
                self.clip.sample = original_sample
                return burst, burst[-1][0]
            self.clip.sample = dispatch
            return cmd
        self.g.plan = reverse_during_ik
        row = self.tick()
        self.assertEqual(row["arm_input_ns"], self.clip.rows[i][0]+2)
        down = self.robot.q.copy()
        tip = self.g.motion.tool(0, down)[0]
        self.assertLess(tip[2], self.g.start[0][2])
        self.assertLessEqual(max(abs(down-initial)), 9.+1e-9)
        self.assertEqual(self.tick()["kind"], "arm")
        self.assertGreater(self.g.motion.tool(0, self.robot.q)[0][2], tip[2])
        self.assertLessEqual(max(abs(self.robot.q-down)), 9.+1e-9)

    def test_lag_waits_without_writes_then_uses_latest_hand(self):
        previous = self.lagging_wrist()
        sent = list(self.robot.sent)
        for _ in range(4):
            frame = self.clip.rows[self.runloop.index]
            frame[4] = 0.  # No jaw write from a deferred input either.
            row = self.tick()
            self.assertEqual(row["kind"], "wait_feedback")
            self.assertIsNone(row["intent"])
            self.assertIsNone(row["arm_sent"])
            self.assertIsNone(self.g.candidate)
            self.assertTrue(self.runloop.running)
            np.testing.assert_array_equal(self.g.last_goal[0, :6], previous)
        self.assertEqual(self.robot.sent, sent)
        self.robot.q = previous.copy()
        frame = self.clip.rows[self.runloop.index]
        frame[5][1] = -.01
        self.assertEqual(self.tick()["kind"], "arm")
        self.assertLess(self.g.motion.tool(0, self.robot.q)[0][2], self.g.start[0][2])
        self.assertLessEqual(max(abs(self.robot.q-previous)), 9.+1e-9)
        self.assertEqual(self.runloop.counts["start"], 1)
        self.assertEqual(self.robot.stops, 0)
        self.assertEqual(self.runloop.counts["jaw"], 0)

    def test_lag_respects_release(self):
        self.lagging_wrist()
        self.assertEqual(self.tick()["kind"], "wait_feedback")
        sent = list(self.robot.sent)
        self.clip.rows[self.runloop.index][3] = 0.
        self.assertEqual(self.tick()["kind"], "stop")
        self.assertEqual(self.robot.sent, sent)
        self.assertEqual(self.robot.stops, 1)

    def test_lag_does_not_hide_cabinet_exit(self):
        self.lagging_wrist()
        self.assertEqual(self.tick()["kind"], "wait_feedback")
        self.pair.fault.update(mode=103, moving=0, path_status=0)
        self.blocked("left passthrough")
        self.assertEqual(self.robot.stops, 1)

    def test_deferred_arm_after_jaw_does_not_repeat_write(self):
        self.until("arm")
        self.clip.rows[self.runloop.index][4] = 0.
        q = self.robot.q.copy()
        with patch.object(self.g, "arm_step", side_effect=[q, None]):
            row = self.tick()
        self.assertEqual(row["kind"], "wait_feedback")
        self.assertIsNone(row["arm_sent"])
        self.assertIsNone(row["intent"])
        self.assertEqual(row["jaw_intent"]["jaw"], 995)
        self.assertEqual(self.tick()["kind"], "arm")
        self.assertEqual(self.runloop.counts["jaw"], 1)
        self.assertEqual(self.robot.stops, 0)

    def test_lag_wait_requires_new_hand_sample_after_catchup(self):
        previous = self.lagging_wrist()
        self.assertEqual(self.tick()["kind"], "wait_feedback")
        self.robot.q = previous.copy()
        self.clip.sample = lambda i: ([], (i+1)*TICK)
        sent = list(self.robot.sent)
        self.assertEqual(self.tick()["kind"], "wait_input")
        self.assertEqual(self.robot.sent, sent)
        self.assertTrue(self.runloop.running)

    def wait_for_seed_mode(self):
        self.until("start")
        sent = list(self.robot.sent)
        self.pair.fault.update(mode=103, moving=0, path_status=0)
        self.assertEqual(self.tick()["kind"], "wait_start")
        self.assertEqual(self.robot.sent, sent)
        self.assertEqual(self.robot.stops, 0)

    def test_delayed_seed_mode(self):
        self.wait_for_seed_mode()
        self.pair.fault.clear()
        self.assertIn(self.tick()["kind"], ("arm", "jaw"))
        self.assertEqual(self.runloop.counts["start"], 1)

    def test_unconfirmed_seed_never_retries(self):
        self.wait_for_seed_mode()
        self.blocked("start unconfirmed")
        self.assertEqual(self.robot.stops, 1)
        self.assertEqual(self.runloop.counts, dict(start=1, arm=0, jaw=0, stopped=1, preview=0))

    def test_release_during_seed_confirmation(self):
        self.wait_for_seed_mode()
        self.clip.rows[self.runloop.index][3] = 0.
        self.assertEqual(self.tick()["kind"], "stop")
        self.assertEqual(self.robot.stops, 1)

    def test_unexpected_idle_ends_stream_before_next_write(self):
        self.until("arm")
        count = len(self.robot.sent)
        self.pair.fault.update(mode=103, moving=0, path_status=0)
        self.blocked("left passthrough")
        self.assertEqual(len(self.robot.sent), count)
        self.assertEqual(self.robot.stops, 1)

    def test_release_waits_for_encoder_settling_without_querying_target(self):
        self.until("arm")
        sent = len(self.robot.sent)
        i = self.runloop.index
        for frame in self.clip.rows[i:i+6]:
            frame[3] = 0.
        with patch.object(self.robot, "idle", side_effect=AssertionError("target read on release")):
            self.assertEqual(self.tick()["kind"], "stop")
            self.robot.q[0] -= .20
            self.pair.fault.update(mode=103, moving=1)
            self.tick()
            self.pair.fault.clear()
            self.robot.q[0] -= .032
            self.tick()
            self.assertTrue(self.runloop.stopping)
            with patch.object(self.robot, "queue_empty", return_value=False):
                self.tick()
                self.assertTrue(self.runloop.stopping)
            self.tick()
            self.assertFalse(self.runloop.stopping)
            self.assertEqual(self.tick()["mode"], "HOLD")
        self.assertEqual(self.robot.stops, 1)
        self.assertEqual(len(self.robot.sent), sent)
        settled = self.robot.q.copy()
        self.until("start")
        np.testing.assert_allclose(self.robot.sent[-1].joints, settled, atol=1e-9)

    def test_head_forward_right_up_and_regrip(self):
        # Face XR +X at pickup, then look elsewhere. Right is XR +Z.
        turned = "0,0,0,0,-0.70710678,0,0.70710678"
        front = "0,0,0,0,0,0,1"
        rows = []
        for k in range(39):
            stamp = (k+1)*TICK
            grip = 4 <= k < 20 or k >= 24
            pos = ("0,0,0" if k < 8 else "0.03,0.01,0.005" if k < 28
                   else "0.03,0.01,-0.015")
            hand = dict(grip=float(grip), trigger=1., pose=pos+",0,0,0,1")
            data = dict(Head=dict(pose=turned if k <= 4 else front),
                        Controller=dict(right=hand), timeStampNs=stamp, appState=dict(focus=True))
            line = "device data"+json.dumps(dict(functionName="Tracking", value=json.dumps(data)))
            rows.append(decode(line, stamp, with_heading=True))
        self.runloop.source = Replay(rows)
        for k in range(len(rows)):
            row = self.tick()
            if k in (19, 38):
                tip = self.g.motion.tool(0, self.robot.sent[-1].joints)[0]
                expected = [2.5, 15., 5.] if k == 19 else [2.5, 25., 5.]
                np.testing.assert_allclose((tip-self.g.start[0])*1000, expected, atol=.003)
                self.assertAlmostEqual(row["hand_delta"]["alignment_deg"], 90. if k == 19 else 0.)

    def test_no_head_at_pickup_does_not_guess_direction(self):
        for k, frame in enumerate(self.clip.rows):
            frame.append(None if k <= 6 else 0.)
        for _ in range(15):
            self.tick()
        self.assertFalse(self.robot.sent)
        self.assertIsNone(self.g.controls.anchor)

    def test_between_tick_release_cancels(self):
        self.until("arm")
        i = self.runloop.index
        frame = deepcopy(self.clip.rows[i])
        frame[0] -= TICK//2
        frame[1] -= TICK//2
        frame[3] = 0.
        self.clip.rows.insert(i, frame)
        self.tick()
        self.assertEqual(self.robot.stops, 1)
        self.assertIsNone(self.g.controls.anchor)
        for _ in range(8):
            self.tick()
        self.assertEqual(len(self.robot.sent), 2)

    def test_release_before_dispatch(self):
        original = self.g.plan
        def release(**kwargs):
            cmd = original(**kwargs)
            if cmd:
                row = deepcopy(self.g.controls.last)
                row[0] += 1
                row[1] += 1
                row[3] = 0.
                once = iter([[row]])
                self.clip.sample = lambda _: (next(once, []), row[0])
            return cmd
        self.g.plan = release
        for _ in range(9):
            self.tick()
        self.assertEqual(self.robot.sent, [])

    def test_lost_focus_stops_once(self):
        self.until("arm")
        self.clip.rows[self.runloop.index][2] = False
        self.blocked("focus")
        self.assertEqual(self.robot.stops, 1)

    def test_stale_input(self):
        self.until("arm")
        self.clip.sample = lambda i: ([], self.g.controls.last[0]+150_000_000)
        self.blocked("stale PICO")
        self.assertEqual(self.robot.stops, 1)

    def test_live_stream_does_not_run_geometry_clearance(self):
        self.until("arm")
        for model in self.g.models:
            model.distances = Stub(side_effect=AssertionError("online clearance called"))
            model.check_self = Stub(side_effect=AssertionError("online self collision called"))
        self.assertEqual(self.tick()["kind"], "arm")
        self.assertEqual(self.robot.stops, 0)

    def test_bad_bus(self):
        self.until("arm")
        self.pair.fault["bus"] = dict(self.g.status["bus"], operate=1)
        self.blocked("gripper bus changed")

    def test_bus_reply_out_of_order(self):
        self.pair.fault.update(bus_requested=1., bus_received=1.001)
        self.blocked("misordered RS485")

    def test_foreign_command(self):
        self.pair.fault["jaw_command"] = 500
        self.blocked("initial jaw target")

    def test_gripper_contact_does_not_send_a_second_target(self):
        self.until("jaw")
        self.pair.fault["gripper"] = {"0x0200":1, "0x0201":2, "0x0202":0}
        self.blocked("contact")
        self.assertEqual(len([x for x in self.robot.sent if x.kind == "jaw"]), 1)

    def grasp_setup(self, held=True):
        reg = 263 if held else 995
        grip = {"0x0200": 1, "0x0201": 2 if held else 1, "0x0202": reg}
        record = dict(self.robot.record, gripper=[grip, grip.copy()])
        if held:
            with self.assertRaisesRegex(ClearanceError, "gripper"):
                Guard(self.stage, record, self.robot.status)
        self.g = self.robot.guard = self.runloop.guard = Guard(
            self.stage, record, self.robot.status, grasp=True)
        self.robot.jaw = reg
        self.robot.command = 0 if held else reg
        if held:
            self.pair.fault["gripper"] = grip
        for frame in self.clip.rows:
            frame[4] = 0.

    def test_restart_held_requires_deliberate_release(self):
        self.grasp_setup()
        self.until("arm")
        for trigger in [0., .8, 0., 1., 1., .6]:
            self.clip.rows[self.runloop.index][4] = trigger
            row = self.tick()
            self.assertEqual(row["kind"], "arm")
            self.assertTrue(row["held"])
            self.assertEqual(row["intent"]["jaw"], 263)
        self.assertEqual(self.runloop.counts["jaw"], 0)
        self.assertEqual(self.tick()["jaw_intent"]["jaw"], 995)
        self.tick()  # RS485 still reports the preceding grasp
        self.pair.fault.clear()
        self.assertFalse(self.tick()["held"])
        self.assertIsNone(self.g.jaw_since)
        self.assertEqual(self.runloop.counts["jaw"], 1)

    def test_regrip_cancels_release_while_holding(self):
        self.grasp_setup()
        self.until("arm")
        i = self.runloop.index
        self.clip.rows[i][4] = 1.
        self.assertTrue(self.tick()["release_armed"])
        self.clip.rows[i+1][3] = 0.
        self.assertEqual(self.tick()["kind"], "stop")
        self.until("arm")
        self.assertFalse(self.tick()["release_armed"])
        self.assertEqual(self.runloop.counts["jaw"], 0)

    def test_close_on_toy_with_trigger_already_loose(self):
        self.grasp_setup(held=False)
        self.until("arm")
        self.clip.rows[self.runloop.index][4] = 1.
        self.assertEqual(self.tick()["jaw_intent"]["jaw"], 0)
        self.robot.jaw_ticks = 0
        for reg, state in [(995, 1), (988, 0), (524, 0), (307, 0), (263, 2), (263, 2)]:
            self.robot.jaw = reg
            self.pair.fault["gripper"] = {"0x0200": 1, "0x0201": state, "0x0202": reg}
            self.assertEqual(self.tick()["kind"], "arm")
        self.assertEqual(self.g.held_at, 263)
        self.assertIsNone(self.g.jaw_since)
        self.assertEqual(self.runloop.counts["jaw"], 1)
        self.assertEqual(self.robot.stops, 0)

    def test_plush_compression_and_rebound_during_follow(self):
        self.grasp_setup(held=False)
        self.tuned_pico()
        self.until("arm")
        self.clip.rows[self.runloop.index][4] = 1.
        self.assertEqual(self.tick()["jaw_intent"]["jaw"], 0)
        self.robot.jaw_ticks = 0
        for reg in (208, 208, 194, 201):
            self.robot.jaw = reg
            self.pair.fault["gripper"] = {"0x0200": 1, "0x0201": 2, "0x0202": reg}
            row = self.tick()
            self.assertTrue(row["held"])
            self.assertEqual(row["kind"], "arm")
            self.assertEqual(row["intent"]["jaw"], reg)
            self.assertAlmostEqual(row["actual_mm"], self.g.curve.mm(reg))
        self.assertEqual(self.runloop.counts["jaw"], 1)
        self.assertEqual(self.robot.stops, 0)
        self.pair.fault["gripper"]["0x0201"] = 3
        self.blocked("object dropped")

    def release_compressed_toy(self):
        self.grasp_setup()
        self.until("arm")
        self.clip.rows[self.runloop.index][4] = 1.
        self.tick()
        self.assertEqual(self.tick()["jaw_intent"]["jaw"], 995)
        self.robot.jaw_ticks = 0
        # Measured held samples, then a synthetic transition to opening.
        for reg, state in [(168, 2), (80, 2), (65, 0)]:
            self.robot.jaw = reg
            self.pair.fault["gripper"].update({"0x0201": state, "0x0202": reg})
            row = self.tick()
            self.assertEqual(row["held"], state == 2)
            self.assertIsNotNone(self.g.jaw_since)
        self.assertEqual(self.g.jaw, 65)

    def test_compression_across_release(self):
        self.release_compressed_toy()
        for reg, state in [(120, 0), (995, 1)]:
            self.robot.jaw = reg
            self.pair.fault["gripper"].update({"0x0201": state, "0x0202": reg})
            self.tick()
        self.assertIsNone(self.g.jaw_since)
        self.assertEqual(self.runloop.counts["jaw"], 1)
        self.assertEqual(self.robot.stops, 0)

    def moving_release(self, reg):
        self.robot.jaw = self.pair.fault["gripper"]["0x0202"] = reg
        self.tick()
        self.assertIsNotNone(self.g.jaw_since)

    def test_release_single_retreat_and_duplicate_samples(self):
        self.release_compressed_toy()
        for reg in (65, 65, 42, 42, 58, 135):
            self.moving_release(reg)
        self.robot.jaw = 995
        self.pair.fault.clear()
        self.tick()
        self.assertIsNone(self.g.jaw_since)
        self.assertEqual(self.runloop.counts["jaw"], 1)
        self.assertEqual(self.robot.stops, 0)

    def test_reversal_after_release_baseline(self):
        self.release_compressed_toy()
        self.moving_release(42)
        self.moving_release(42)
        self.robot.jaw = self.pair.fault["gripper"]["0x0202"] = 30
        self.blocked("unexpected jaw reversal")

    def test_reversal_after_opening_progress(self):
        self.release_compressed_toy()
        self.moving_release(100)
        self.robot.jaw = self.pair.fault["gripper"]["0x0202"] = 80
        self.blocked("unexpected jaw reversal")

    def test_drop_during_release_transition(self):
        self.release_compressed_toy()
        self.pair.fault["gripper"]["0x0201"] = 3
        self.blocked("object dropped")

    def test_manual_drop_reopen_regrasp_same_stream(self):
        self.grasp_setup()
        self.g.manual_recovery = True
        self.tuned_pico()
        self.robot.command = 66
        self.until("arm")
        for i, (state, reg) in enumerate([(2, 181), (2, 129)] + [(3, 66)]*8):
            self.robot.jaw = reg
            self.pair.fault["gripper"].update({"0x0201": state, "0x0202": reg})
            self.clip.rows[self.runloop.index][4] = 1.
            row = self.tick()
            self.assertEqual(row["kind"], "arm")
            self.assertEqual(row["gripper"]["0x0201"], state)
            self.assertTrue({"drop_event", "drop_count", "dropped"}.isdisjoint(row))
            self.assertEqual(self.g.dropped, i >= 2)
            self.assertEqual(row["held"], i < 2)
        self.assertEqual(self.runloop.counts["jaw"], 0)
        self.assertEqual(self.tick()["jaw_intent"]["jaw"], 995)
        self.tick()
        self.assertIsNotNone(self.g.jaw_since)
        self.pair.fault.clear()
        self.tick()
        self.assertFalse(self.g.dropped)
        self.clip.rows[self.runloop.index][4] = 1.
        self.assertEqual(self.tick()["jaw_intent"]["jaw"], 0)
        self.robot.jaw_ticks = 0
        self.robot.jaw = 250
        self.pair.fault["gripper"] = {"0x0200":1, "0x0201":2, "0x0202":250}
        row = self.tick()
        self.assertTrue(row["held"])
        self.assertEqual(self.runloop.counts["jaw"], 2)
        self.assertEqual(self.runloop.counts["start"], 1)
        self.assertEqual(self.robot.stops, 0)
        self.pair.fault["gripper"]["0x0201"] = 3
        self.assertEqual(self.tick()["kind"], "arm")
        self.assertTrue(self.g.dropped)
        self.clip.rows[self.runloop.index][3] = 0.
        self.assertEqual(self.tick()["kind"], "stop")

    def test_manual_latched_drop_start_no_spurious_event(self):
        self.grasp_setup()
        grip = {"0x0200":1, "0x0201":3, "0x0202":66}
        record = dict(self.robot.record, gripper=[grip, grip.copy()])
        with self.assertRaisesRegex(ClearanceError, "gripper"):
            Guard(self.stage, record, self.robot.status, grasp=True)
        self.g = self.robot.guard = self.runloop.guard = Guard(
            self.stage, record, self.robot.status, grasp=True, manual_recovery=True)
        self.robot.command = self.robot.jaw = 66
        self.pair.fault["gripper"] = grip
        self.until("arm")
        row = self.tick()
        self.assertTrue(self.g.dropped)
        self.assertEqual(row["gripper"]["0x0201"], 3)
        self.assertEqual(self.runloop.counts["jaw"], 0)
        self.robot.command = 250
        self.blocked("cabinet jaw target changed")

    def test_drop_stops_no_open_or_retry(self):
        self.grasp_setup()
        self.until("arm")
        self.pair.fault["gripper"]["0x0201"] = 3
        self.blocked("object dropped")
        self.assertEqual(self.robot.stops, 1)
        self.assertEqual(self.runloop.counts["jaw"], 0)

    def test_uncommanded_loss_stops(self):
        self.grasp_setup()
        self.until("arm")
        self.pair.fault["gripper"]["0x0201"] = 1
        self.blocked("lost grasp")

    def test_contact_during_opening_is_not_a_grasp(self):
        self.g.grasp = True
        self.until("jaw")
        self.pair.fault["gripper"] = {"0x0200": 1, "0x0201": 2, "0x0202": 10}
        self.blocked("unexpected gripper contact")

    def test_latched_drop_only_confirms_post_fault_halt(self):
        self.grasp_setup()
        self.until("arm")
        d = self.sdk_adapter()
        d.active = True
        d.sample_bus = Stub()
        d.idle = Stub()
        self.g.command_reg = self.robot.command = self.robot.jaw = 66
        self.pair.fault["gripper"].update({"0x0201": 3, "0x0202": 66})
        stopped = dict(self.robot.read(), **self.pair.fault)
        stopped.update(mode=103, moving=0, path_status=0)
        d.read = lambda: stopped
        with patch("pico_device.time.sleep"):
            d.verify_halt(after_drop=True)
        d.idle.assert_called_once()
        for after_drop, moving, reg in [(False, 0, 66), (True, 1, 66), (True, 0, 129)]:
            stopped["moving"] = moving
            stopped["gripper"]["0x0202"] = reg
            with patch("pico_device.time.monotonic", side_effect=[0]+[.1]*7+[2]), patch("pico_device.time.sleep"):
                with self.assertRaises(TimeoutError):
                    d.verify_halt(after_drop=after_drop)
        d.idle.assert_called_once()

    def test_halt_verification_with_grasp(self):
        self.grasp_setup()
        self.tick()
        d = self.sdk_adapter()
        d.status = self.robot.status
        # Compression since the last follow frame must not mask a stopped arm.
        self.robot.jaw = self.pair.fault["gripper"]["0x0202"] = 194
        d.read = lambda: dict(self.robot.read(), **self.pair.fault)
        d.sample_bus = Stub()
        d.idle = Stub()
        with patch("pico_device.time.sleep"):
            d.verify_halt()
        d.idle.assert_called_once()

    def test_periodic_halt_keeps_five_stable_deltas_and_accounts_for_io(self):
        d = self.sdk_adapter()
        now = [0.]
        starts = []
        d.guard.command_reg = self.robot.jaw
        d.sample_bus = Stub()
        d.idle = Stub()
        def advance(seconds):
            now[0] += seconds
        def read():
            starts.append(now[0])
            advance(.040)
            # A moving sample must reset the stability counter.
            return dict(self.robot.read(), moving=int(len(starts) == 3))
        d.read = read
        with patch("pico_device.time.monotonic", side_effect=lambda: now[0]), \
             patch("pico_device.time.sleep", side_effect=advance):
            d.verify_halt(after_drop=True, sample_period=.05)
        np.testing.assert_allclose(starts, np.arange(8)*.05)
        self.assertEqual(d.sample_bus.call_count, 8)
        d.idle.assert_called_once()

    def test_halt_timeout_reports_the_last_reset_even_after_stable_reads(self):
        d = self.sdk_adapter()
        d.guard.command_reg = self.robot.jaw
        d.sample_bus = Stub()
        d.idle = Stub()
        d.read = Stub(side_effect=[dict(self.robot.read(), moving=int(i == 3))
                                   for i in range(1, 8)])
        with patch("pico_device.time.monotonic", side_effect=[0]+[.1]*7+[2]), \
             patch("pico_device.time.sleep"):
            with self.assertRaisesRegex(TimeoutError, "samples=7, stable=4/5, last reset=#3 motion,"):
                d.verify_halt(after_drop=True)
        d.idle.assert_not_called()

    def test_stale_feedback_and_rogue_motion(self):
        self.pair.fault["index"] = 1
        self.blocked("unordered")

    def test_rogue_motion(self):
        self.pair.fault.update(mode=100, moving=1)
        self.blocked("unexpected cabinet motion")

    def test_feedback_without_collision_sweep(self):
        self.until("arm")
        self.robot.q[0] += .14
        self.assertEqual(self.tick()["kind"], "arm")
        self.assertEqual(self.robot.stops, 0)

    def test_single_arm_batches_match_calibrated_scalar_sweeps(self):
        # Exercise different jaw gaps, rejected poses and splits across a batch.
        rng = np.random.default_rng(136)
        q = rng.uniform(self.g.low, self.g.high, (32, 6))
        a = np.column_stack((q, rng.uniform(.00005, .145, len(q))))
        b = np.column_stack((q + rng.uniform(-1, 1, q.shape), rng.uniform(.00005, .145, len(q))))
        for model in self.g.models:
            clear = []
            for i, (start, end) in enumerate(zip(a, b)):
                try:
                    model.segment(start[None], end[None])
                except ClearanceError as exc:
                    with self.assertRaises(ClearanceError) as batch:
                        model.single_arm_segments(start[None], end[None])
                    self.assertEqual(str(batch.exception), str(exc))
                else:
                    clear.append(i)
            self.assertTrue(0 < len(clear) < len(a))
            indices = np.resize(clear, 135)
            model.single_arm_segments(a[indices], b[indices])
            with self.assertRaises(ClearanceError):
                model.single_arm_segments(a, b)
            with self.assertRaises(ClearanceError):
                model.single_arm_segments(a, b * np.nan)

    def test_tcp_mismatch(self):
        self.pair.fault["tcp_mm_deg"] = [0.]*6
        self.blocked(r"TCP disagrees.*position=.*/0\.5 mm, angle=.*/0\.10 deg")

    def test_tcp_angle_override_only_during_reported_motion(self):
        def check(angle, *, running=True, moving=1, offset=0.):
            row = dict(self.robot.read(), mode=109 if running else 103, moving=moving)
            tcp = row["tcp_mm_deg"]
            tcp[0] += offset
            rot = Rotation.from_rotvec(tcp[3:], degrees=True)
            tcp[3:] = (Rotation.from_euler("z", angle, degrees=True) * rot).as_rotvec(degrees=True).tolist()
            self.g.feedback(row, running=running)

        with self.assertRaisesRegex(ClearanceError, "/0.10 deg"):
            check(.11522)
        self.g.MOVING_TCP_ANGLE_DEG = .12
        check(.11522, offset=.47841)
        with self.assertRaisesRegex(ClearanceError, "/0.12 deg"):
            check(.12001)
        with self.assertRaisesRegex(ClearanceError, "/0.5 mm"):
            check(.09, offset=.501)
        for running in (True, False):
            with self.assertRaisesRegex(ClearanceError, "/0.10 deg"):
                check(.11522, running=running, moving=0)

    def test_slow_feedback_does_not_interrupt_follow(self):
        self.until("arm")
        self.pair.read_delay = .052
        self.assertEqual(self.tick()["kind"], "arm")
        self.assertEqual(self.robot.stops, 0)

    def test_feedback_uses_next_tick_without_post_send_delay(self):
        self.until("arm")
        self.pair.read_delay = .030
        self.robot.ack_ms = 8.4
        due = self.pair.now + .050

        def advance(seconds):
            self.pair.now += seconds

        with patch("pico_bridge.time.sleep", side_effect=advance):
            first = self.runloop.tick(self.pair, due, scheduled=True)
            second = self.runloop.tick(self.pair, due+.050, scheduled=True)
            self.assertAlmostEqual(second["arm_sent"]-first["arm_sent"], .050)
            # A late reply must finish before the next read, with no extra delay.
            self.robot.ack_ms = 24.
            slow = self.runloop.tick(self.pair, due+.100, scheduled=True)
            following = self.runloop.tick(self.pair, due+.150, scheduled=True)
            self.assertAlmostEqual(following["started"], slow["arm_sent"]+.024)
            self.assertAlmostEqual(following["arm_sent"]-slow["arm_sent"], .054)

    def test_slow_reply_does_not_retry(self):
        send = self.robot.submit
        def late(cmd):
            send(cmd)
            self.pair.now += .035
        self.robot.submit = late
        self.until("arm")
        self.assertEqual(len(self.robot.sent), 2)
        self.assertEqual(self.robot.stops, 0)
        self.assertFalse(self.runloop.closed)

    def test_sdk_read_once(self):
        d = object.__new__(ReadOnly)
        d.pending_bus = {"bus": self.g.status["bus"]}
        d.reader, d.sdk, d.handle = Stub(), Stub(), 7
        d.reader.state.return_value = {}
        d.path_status = lambda: (0, 1)
        def registers(handle, addr, count, data):
            self.assertEqual((handle, addr, count), (7, 100, 4))
            data[:] = [17, 1, 0, 21]
            return 0
        d.sdk.cr_get_int16RegValue.side_effect = registers
        row = d.read()
        self.assertEqual(row["gripper"], {"0x0202":17, "0x0200":1, "0x0201":0})
        self.assertEqual(row["jaw_command"], 21)
        with self.assertRaisesRegex(ClearanceError, "missing fresh"):
            d.read()
        d.sdk.cr_get_int16RegValue.assert_called_once()

    def test_only_bus_config_can_be_reused(self):
        d = self.sdk_adapter()
        d.reader = Stub()
        d.reader.state.side_effect = lambda: {}
        d.path_status = Stub(return_value=(0, -1))
        d.sdk.cr_get_int16RegValue.return_value = 0
        self.g.command_reg = self.g.jaw
        with patch("pico_device.gripper_bus", return_value=d.status["bus"]) as query, \
                patch("pico_device.time.monotonic") as clock:
            def frame(t):
                clock.return_value = t
                d.sample_bus()
                return d.read()
            self.assertFalse(frame(1.)["bus_cached"])
            self.assertFalse(frame(1.05)["bus_cached"])
            d.active = True
            self.assertTrue(frame(1.10)["bus_cached"])
            self.assertEqual(frame(1.20)["bus_sampled"], 1.05)
            self.assertFalse(frame(1.26)["bus_cached"])
            self.g.jaw_since = 3
            self.assertFalse(frame(1.31)["bus_cached"])
            self.g.jaw_since, self.g.held_at = None, 0
            self.assertFalse(frame(1.36)["bus_cached"])
            self.g.held_at = None
            d.active = False
            self.assertFalse(frame(1.41)["bus_cached"])
            self.assertEqual(query.call_count, 6)
            for rpc in (d.reader.state, d.path_status, d.sdk.cr_get_int16RegValue):
                self.assertEqual(rpc.call_count, 8)

    def test_submit_rechecks_cached_configuration_after_planning(self):
        d = self.sdk_adapter()
        for kind, age, cached, refresh in [
                ("arm", .199, True, False), ("arm", .200, True, True),
                ("arm", .268, True, True), ("jaw", .010, True, True),
                ("arm", .268, False, False), ("jaw", .010, False, False)]:
            with self.subTest(kind=kind, age=age, cached=cached):
                d.cached_at = 0. if cached else None
                row = {"received": .211, "bus_cached": cached}
                cmd = Request(kind, tuple(self.robot.q), self.g.jaw)
                with patch("pico_device.gripper_bus", return_value=d.status["bus"]) as query, \
                        patch("pico_device.time.monotonic", side_effect=[age,age+.009,age+.009]):
                    d.refresh_bus_for_submit(cmd, row)
                self.assertEqual(query.call_count, int(refresh))
                self.assertEqual(row["received"], .211)
                self.assertEqual(d.cached_at, None if refresh or not cached else 0.)
                if refresh:
                    self.assertAlmostEqual(row["bus_recheck_ms"], 9.)
                    self.assertEqual(d.bus_sample, (d.status["bus"], age+.009))
                else:
                    self.assertNotIn("bus_recheck_ms", row)

    def test_submit_refresh_cannot_reuse_failed_or_changed_configuration(self):
        d = self.sdk_adapter()
        cmd = Request("arm", tuple(self.robot.q), self.g.jaw)
        for response, error in [(dict(d.status["bus"],operate=1), ClearanceError),
                                (RuntimeError("failed read"), RuntimeError)]:
            d.cached_at = 0.
            d.bus_sample = (d.status["bus"],0.)
            with patch("pico_device.gripper_bus", side_effect=[response]), \
                    patch("pico_device.time.monotonic", return_value=.268):
                with self.assertRaises(error):
                    d.refresh_bus_for_submit(cmd, {})
                self.assertIsNone(d.bus_sample)
                with self.assertRaisesRegex(ClearanceError, "fresh RS485"):
                    d.submit(cmd)
        d.sdk.cr_path_download.assert_not_called()
        d.sdk.cr_set_int16RegValue.assert_not_called()

    def test_config_expiry_or_change_blocks_without_download(self):
        d = self.sdk_adapter()
        d.active = True
        d.cached_at = 1.
        with patch("pico_device.time.monotonic", return_value=1.26):
            with self.assertRaisesRegex(ClearanceError, "fresh RS485"):
                d.submit(Request("arm", tuple(self.robot.q), self.g.jaw))
        with patch("pico_device.time.monotonic", return_value=1.05):
            with self.assertRaisesRegex(ClearanceError, "fresh RS485"):
                d.submit(Request("jaw", tuple(self.robot.q), 995))
        with patch("pico_device.gripper_bus", return_value=dict(d.status["bus"], operate=1)):
            with self.assertRaisesRegex(ClearanceError, "bus changed"):
                d.refresh_bus()
        self.assertIsNone(d.bus_sample)
        d.sdk.cr_path_download.assert_not_called()
        d.sdk.cr_set_int16RegValue.assert_not_called()

    def test_trigger_after_cache_hit_rechecks_before_writing(self):
        self.until("arm")
        self.pair.fault["bus_cached"] = True
        self.robot.refresh_bus = Stub(side_effect=ClearanceError("gripper bus changed"))
        with self.assertRaisesRegex(ClearanceError, "bus changed"):
            self.until("jaw")
        self.robot.refresh_bus.assert_called_once()
        self.assertFalse(any(c.kind == "jaw" for c in self.robot.sent))
        self.assertEqual(self.robot.stops, 1)

    def test_release_during_bus_recheck_cancels_write(self):
        self.until("arm")
        self.pair.fault["bus_cached"] = True
        self.clip.rows[self.runloop.index][4] = 0.
        def release():
            row = deepcopy(self.g.controls.last)
            row[0] += 1
            row[1] += 1
            row[3] = 0.
            once = iter([[row]])
            self.clip.sample = lambda _: (next(once, []), row[0])
        self.robot.refresh_bus = release
        before = len(self.robot.sent)
        self.assertEqual(self.tick()["kind"], "stop")
        self.assertEqual(len(self.robot.sent), before)
        self.assertEqual(self.robot.stops, 1)

    def test_cached_trigger_success_writes_once(self):
        self.until("arm")
        self.pair.fault["bus_cached"] = True
        self.clip.rows[self.runloop.index][4] = 0.
        self.robot.refresh_bus = Stub()
        row = self.tick()
        self.robot.refresh_bus.assert_called_once()
        self.assertTrue(row["bus_cached"])
        self.assertIsNotNone(row["bus_recheck_ms"])
        self.assertEqual([c.kind for c in self.robot.sent[-2:]], ["jaw", "arm"])
        self.assertEqual(self.runloop.counts["jaw"], 1)

    def test_actual_position_vs_command(self):
        self.until("jaw")
        self.assertNotEqual(self.g.jaw, self.g.command_reg)
        self.tick()
        self.assertEqual(self.g.jaw, 0)
        self.assertIsNotNone(self.g.jaw_since)

    def test_release_during_jaw_step(self):
        self.until("jaw")
        sent = list(self.robot.sent)
        for i in range(self.runloop.index, self.runloop.index+15):
            self.clip.rows[i][3] = 0.
            self.clip.rows[i][4] = 0.
            self.tick()
        self.assertEqual(self.robot.sent, sent)
        self.assertIsNone(self.g.jaw_since)
        self.assertEqual(self.g.jaw, sent[-1].jaw)
        self.assertEqual(self.robot.stops, 1)

    def test_full_trigger_sweep(self):
        rows = []
        for i in range(1400):
            t = (i+1)*TICK
            rows.append([t, t, True, float(i >= 5), float(not 10 <= i < 700),
                         [0., 0., 0., 0., 0., 0., 1.]])
        self.clip = self.runloop.source = Replay(rows)
        feedback = [self.tick()["actual_mm"] for _ in rows]
        self.assertGreater(sum(x.kind == "jaw" for x in self.robot.sent), 0)
        self.assertGreaterEqual(feedback[699], 144.)
        self.assertLessEqual(feedback[-1], 1.05)
        self.assertGreater(max(abs(np.diff(feedback))), 2.0)
        self.assertIsNone(self.g.jaw_since)

    def test_slow_jaw_write_does_not_retry(self):
        original = self.robot.submit
        def timeout(cmd):
            original(cmd)
            if cmd.kind == "jaw":
                self.pair.now += .050
        self.robot.submit = timeout
        self.until("jaw")
        self.assertFalse(self.runloop.closed)
        self.assertEqual([c.kind for c in self.robot.sent].count("jaw"), 1)
        self.assertTrue(self.robot.active)

    def test_small_motion_immediately_after_pickup(self):
        for _ in range(11):
            self.tick()
        result = self.tick()
        self.assertAlmostEqual(result["hand_delta"]["xyz_mm"][2], 4.)
        self.assertEqual(result["intent"]["kind"], "arm")
        self.assertEqual(result["index"], 11)

    def test_rotation_crosses_pi_without_reversal(self):
        for i, frame in enumerate(self.clip.rows[:22]):
            angle = np.deg2rad(10.*max(0, i-10))
            frame[5] = [0., 0., 0., 0., float(np.sin(angle)), 0., float(np.cos(angle))]
        for _ in range(22):
            self.tick()
        self.assertAlmostEqual(np.degrees(self.g.controls.turn[1]), 220.)
        self.assertAlmostEqual(self.g.hand_delta()["angle_deg"], 11.)

    def test_joint_travel_limit(self):
        end = self.g.actual[0, :6].copy()
        end[0] = self.g.high[0] + .01
        with self.assertRaisesRegex(ClearanceError, "joint limits"):
            self.g.limits(end)

    def test_feedback_fixture(self):
        row = self.robot.record["last"]
        self.g.feedback(dict(row, bus=self.robot.status["bus"], jaw_command=0), running=False)
        self.assertLess(abs(self.g.actual[0, 0]-row["q_deg"][0]), 1e-8)

    def test_invalid_tool_and_limits(self):
        record = dict(self.robot.record, offset=[0,0,1,0,0,0])
        with self.assertRaises(ClearanceError):
            Guard(self.stage, record, self.robot.status)
        with self.assertRaises(ClearanceError):
            Guard(self.stage, self.robot.record, dict(self.robot.status, queue=1))

    def sdk_adapter(self):
        # Exercise the actual Cabinet adapter with ctypes-compatible stubs.
        d = object.__new__(Cabinet)
        d.guard, d.sdk, d.handle, d.path_index, d.active = self.g, Stub(), 7, 4, False
        d.status = self.robot.status
        d.pending_bus = d.bus_sample = d.cached_at = None
        d.sdk.cr_path_action.return_value = d.sdk.cr_path_download.return_value = 0
        d.sdk.cr_set_int16RegValue.return_value = d.sdk.cr_moveControl.return_value = 0
        d.path_status = lambda: (0, -1)
        def slots(h, ids, n):
            ids[0] = 3
            ct.cast(n, ct.POINTER(ct.c_int))[0] = 1
            return 0
        d.sdk.cr_path_all_index_get.side_effect = slots
        self.robot.free_slot = d.free_slot
        self.robot.path_index = 4
        def send(cmd):
            d.submit(cmd)
            self.robot.sent.append(cmd)
            self.robot.active = d.active
            self.robot.q = np.array(cmd.joints)
            self.robot.command = self.robot.jaw = cmd.jaw
        def stop():
            d.stop()
            self.robot.active = False
            self.robot.stops += 1
        self.robot.submit, self.robot.stop = send, stop
        return d

    def test_sdk_stream_path_and_release(self):
        d = self.sdk_adapter()
        for _ in range(45):
            self.tick()
        self.assertEqual([c.args for c in d.sdk.cr_path_action.call_args_list], [(7,4,2), (7,4,0)])
        operations = [c[0] for c in d.sdk.mock_calls
                      if c[0] in ("cr_path_action", "cr_path_download")]
        self.assertEqual(operations[:2], ["cr_path_action", "cr_path_download"])
        self.assertEqual(operations[-1], "cr_path_action")
        commands = [c for c in self.robot.sent if c.kind in ("start", "arm")]
        self.assertEqual(d.sdk.cr_path_download.call_count, len(commands))
        self.assertGreater(len(commands), 25)
        for call, cmd in zip(d.sdk.cr_path_download.call_args_list, commands):
            handle, data = call.args
            self.assertEqual((handle, data.pathPara.index, data.pathPara.moveType), (7,4,0))
            self.assertEqual(data.pathData.pathPointsNum, 1)
            self.assertEqual(data.pathData.moveTime, 2)
            self.assertEqual(tuple(data.pathData.pathPoints[0].jointpos), cmd.joints)
            np.testing.assert_allclose(tuple(data.pathData.pathPoints[0].pose),
                                       self.g.tcp(cmd.point(self.g.curve)), atol=1e-9)
        h, addr, n, reg = d.sdk.cr_set_int16RegValue.call_args.args
        self.assertEqual((h, addr, n), (7,103,1))
        self.assertGreater(reg[0], 0)
        d.sdk.cr_moveControl.assert_not_called()

    def test_occupied_slot_not_started(self):
        d = self.sdk_adapter()
        d.path_index = 3
        for _ in range(6):
            self.tick()
        self.blocked("slot occupied")
        d.sdk.cr_path_action.assert_not_called()
        d.sdk.cr_path_download.assert_not_called()

    def test_no_other_active_path(self):
        self.pair.fault.update(path_status=1, path_index=2)
        self.blocked("unexpected active path")

    def test_foreign_path_after_start(self):
        self.until("start")
        self.pair.fault.update(path_index=3)
        self.blocked("foreign active path")
        self.assertEqual(self.robot.stops, 1)
        self.assertFalse(any(c.kind == "arm" for c in self.robot.sent))

    def test_rejected_seed_never_retries(self):
        d = self.sdk_adapter()
        d.sdk.cr_path_download.side_effect = TimeoutError("no seed reply")
        for _ in range(7):
            self.tick()
        self.blocked("no seed reply")
        d.sdk.cr_path_download.assert_called_once()
        self.assertEqual([c.args[-1] for c in d.sdk.cr_path_action.call_args_list], [2,0])

    def test_lost_packet_reply_no_retry(self):
        d = self.sdk_adapter()
        self.until("start")
        d.sdk.cr_path_download.side_effect = TimeoutError("download timeout")
        self.blocked("download timeout")
        self.assertEqual(d.sdk.cr_path_download.call_count, 2)
        self.assertEqual(self.robot.stops, 1)

    def test_unchecked_or_repeated_packet(self):
        d = self.sdk_adapter()
        with self.assertRaisesRegex(ClearanceError, "unverified"):
            d.submit(Request("arm", tuple(self.robot.q), 0))
        self.until("arm")
        with self.assertRaisesRegex(ClearanceError, "repeated"):
            d.submit(self.robot.sent[-1])
        self.assertEqual(d.sdk.cr_path_download.call_count, 2)

    def test_failed_stop_and_fallback(self):
        d = self.sdk_adapter()
        self.until("arm")
        d.sdk.cr_path_action.side_effect = TimeoutError("lost stop reply")
        self.pair.fault.update(mode=112)
        self.robot.verify_halt = Stub()
        self.blocked("STOP UNCONFIRMED")
        d.sdk.cr_moveControl.assert_called_once_with(7, 0)

    def test_stale_live_input_skips_and_resumes(self):
        self.runloop.live = True
        self.until("arm")
        self.pair.fault.update(path_status=0, path_index=-1)
        normal = self.clip.sample
        sent = list(self.robot.sent)
        self.clip.sample = lambda i: ([], (i+1)*TICK)
        for _ in range(4):
            self.assertEqual(self.tick()["kind"], "wait_input")
        self.assertFalse(self.runloop.closed)
        self.assertTrue(self.runloop.running)
        self.assertEqual(self.robot.sent, sent)
        self.assertEqual(self.robot.stops, 0)
        self.clip.sample = normal
        self.assertEqual(self.tick()["kind"], "arm")
        self.assertEqual(self.runloop.counts["start"], 1)

    def test_same_unexpired_report_does_not_send_or_drop_grip(self):
        self.runloop.live = True
        self.until("arm")
        normal = self.clip.sample
        sent = list(self.robot.sent)
        self.clip.sample = lambda i: ([], (i+1)*TICK-1)
        self.assertEqual(self.tick()["kind"], "wait_input")
        self.assertEqual(self.robot.sent, sent)
        self.assertEqual(self.robot.stops, 0)
        self.assertTrue(self.runloop.running)
        self.clip.sample = normal
        self.assertEqual(self.tick()["kind"], "arm")
        self.assertEqual(self.runloop.counts["start"], 1)

    def test_gap_during_start_waits_for_new_input(self):
        self.runloop.live = True
        self.until("slot")
        normal = self.clip.sample
        self.clip.sample = lambda i: ([], (i+1)*TICK)
        self.assertEqual(self.tick()["kind"], "wait_input")
        self.assertFalse(self.robot.sent)
        self.clip.sample = normal
        self.assertEqual(self.tick()["kind"], "start")
        self.assertEqual(self.robot.stops, 0)

    def test_gap_during_jaw_does_not_reissue_command(self):
        self.runloop.live = True
        self.until("jaw")
        sent = list(self.robot.sent)
        self.clip.sample = lambda i: ([], (i+1)*TICK)
        for _ in range(6):
            self.assertEqual(self.tick()["kind"], "wait_input")
        self.assertEqual(self.robot.sent, sent)
        self.assertEqual(self.robot.stops, 0)
        self.assertIsNone(self.g.jaw_since)

    def test_end_held_stops_once(self):
        self.until("arm")
        self.runloop.finish()
        self.runloop.finish()
        self.assertEqual(self.robot.stops, 1)
        self.assertFalse(self.robot.active)

    def test_invalid_packet(self):
        with self.assertRaises(ValueError):
            packet(-1, self.robot.q, [0.]*6)
        with self.assertRaises(ValueError):
            packet(1, [np.nan]*6, [0.]*6)

    def test_no_target_without_measured_state(self):
        self.until("start")
        self.pair.fault.update(q_deg=[float("nan")]*6)
        with self.assertRaises(ValueError):
            self.tick()
        self.assertTrue(self.runloop.closed)
        self.assertEqual(self.robot.stops, 1)

    def test_direct_stream_keeps_reading_when_file_path_is_idle(self):
        self.until("arm")
        self.pair.fault.update(path_status=10001, path_index=-1)
        self.assertEqual(self.tick()["kind"], "arm")
        self.assertEqual(self.runloop.counts["start"], 1)

if __name__ == "__main__":
    unittest.main(verbosity=2)
