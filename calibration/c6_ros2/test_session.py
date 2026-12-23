"""Run only with run.sh test (isolated network and temporary build directory)."""
import ctypes as ct
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock as Stub

import numpy as np
from pxr import Usd

from clearance import ROOT, SCENE, ClearanceError, check_path, pose_issues, right_models
from drive import Drive, Point
from feedback import State
from mock import Mock, MockLift, fixture
from lift import LiftDrive, prepare_lift
from read_pose import DRIVER, SerialSettings, gripper_reader, gripper_bus
from session import run
from trial import ACC, BASELINE, CLOSED, SPEED, START, STEP, execute, prepare


class Loop:
    def __init__(self, robot, **fault):
        self.robot = robot
        self.fault = fault
        self.t = 1.

    def sleep(self, dt):
        self.t += dt

    def frame(self, i, deadline, target):
        row = dict(self.robot.read(), index=i, started=self.t, received=self.t+.01)
        self.t += .012
        if i == self.fault.get("when", BASELINE+1):
            row.update(self.fault)
        return row

    def goal(self, q):
        return q.copy()

    def run(self):
        return execute(self, self.robot.guard, self.robot, clock=lambda: self.t, sleep=self.sleep)


class TestTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stage = Usd.Stage.Open(str(SCENE))

    def test_cpp_layout(self):
        from pico_stream import PathData, PathDownloadData, PathPara, PathPoint, PathRunMsg
        binary = Path(os.environ["TMPDIR"])/"abi"
        subprocess.run(["/usr/bin/g++", "-std=c++17", "-I"+str(DRIVER/"include"),
                        str(Path(__file__).with_name("abi.cpp")), "-o", str(binary)],
                       check=True, env=dict(os.environ, LD_PRELOAD="", LD_LIBRARY_PATH=""))
        fields = {}
        for line in subprocess.check_output([str(binary)], text=True).splitlines():
            name, field, offset = line.split()
            fields.setdefault(name, []).append(int(offset))
        for name, struct in (("PointControlPara", Point), ("RobotStateData", State),
                             ("PathData", PathData), ("PathPoint", PathPoint),
                             ("PathRunMsg", PathRunMsg), ("PathPara", PathPara), ("PathDownloadData", PathDownloadData),
                             ("SerialCommSettings", SerialSettings)):
            self.assertEqual(fields[name], [ct.sizeof(struct)] +
                             [getattr(struct,k).offset for k,_ in struct._fields_])

    def test_separate_rs485_ports(self):
        # Same station number and same feedback addresses, distinct physical ports.
        class Cabinet:
            tool_op, jaw_target, command_address = 1, 0, 259
            tool_count, tool_ms, tool_auto, tool_maps = 1, 100, 0, 3

            def cr_cfg_comm_modbus_slave_count(self, h, port, n):
                n._obj.value = [self.tool_count, 1, 0][port]
                return 0

            def cr_cfg_comm_serial_setting_get(self, h, port, serial):
                x = serial._obj
                x.serialCommType, x.baudRate, x.dataBits = 1, 10, 8
                x.stopBits, x.modbusSlaveNo = 1., 1
                return 0

            def cr_cfg_comm_modbus_slave_get(self, h, port, index, data):
                data[:] = [1-port, 1, 0, 0, 0, 0, 100 if port else self.tool_ms,
                           self.tool_op if port == 0 else 0, 0 if port else self.tool_auto]
                return 0

            def cr_cfg_comm_modbus_addr_map_count(self, h, port, station, n):
                n._obj.value = 4 if port else self.tool_maps
                return 0

            def cr_cfg_comm_modbus_addr_map_get(self, h, port, station, i, data):
                data[:] = [3 if i == 3 else 2, [514,512,513,self.command_address][i], 1, 100+i, 0]
                return 0

            def cr_get_int16RegValue(self, h, start, count, data):
                data[:] = [0, 1, 1, self.jaw_target][:count]
                return 0

        sdk = Cabinet()
        self.assertEqual(gripper_bus(sdk, 7)["port"], 1)
        self.assertEqual(gripper_bus(sdk, 7)["operate"], 0)
        read = gripper_reader(sdk, 7, require_closed_target=True)
        self.assertEqual(read(), CLOSED)
        sdk.tool_ms, sdk.tool_maps = 5, 0
        self.assertEqual(gripper_reader(sdk, 7)(), CLOSED)
        for attr, value in (("tool_op", 0), ("tool_auto", 1), ("tool_maps", 1),
                            ("tool_count", 2), ("tool_ms", 100)):
            old = getattr(sdk, attr)
            setattr(sdk, attr, value)
            with self.assertRaisesRegex(ValueError, "RS485"):
                gripper_reader(sdk, 7)
            setattr(sdk, attr, old)
        sdk.jaw_target = 10
        with self.assertRaisesRegex(ValueError, "command"):
            read()
        sdk.tool_count = 0
        self.assertEqual(gripper_reader(sdk, 7)(), CLOSED)
        sdk.command_address = 258
        with self.assertRaisesRegex(ValueError, "mapping changed"):
            gripper_reader(sdk, 7)
        sdk.tool_count = 1
        with self.assertRaisesRegex(ValueError, "mapping changed"):
            gripper_reader(sdk, 7)
        sdk.tool_op = 0
        with self.assertRaisesRegex(ValueError, "conflicting"):
            gripper_reader(sdk, 7)

    def test_one_goal_and_settle(self):
        robot = Mock(self.stage)
        loop = Loop(robot)
        rows = loop.run()
        self.assertEqual(robot.stops, 0)
        self.assertGreater(robot.summary["envelope_table_mm"], 10)
        self.assertAlmostEqual(rows[-1]["q_deg"][-1]-rows[0]["q_deg"][-1], STEP)
        self.assertTrue(all(row["mode"] == 103 and row["error_deg"] <= .01 for row in rows[-5:]))
        with self.assertRaisesRegex(ValueError, "already used"):
            loop.run()

    def test_recorded_wrist_motion(self):
        """Recheck the measured samples and interpolation offline, never send them."""
        folder = Path(__file__).with_name("validation")
        trial = json.loads((folder/"scheduled_trial.json").read_text())
        after = json.loads((folder/"after_third.json").read_text())
        plan, rows = trial["plan"], trial["feedback"]
        self.assertEqual(trial["motion_requests"], 1)
        self.assertEqual(after["motion_requests"], 0)
        start, goal = np.array(plan["start_deg"]), np.array(plan["goal_deg"])
        np.testing.assert_allclose(goal-start, [0, 0, 0, 0, 0, STEP], atol=1e-9)
        self.assertEqual([r["index"] for r in rows], list(range(len(rows))))
        self.assertTrue(all(r["gripper"] == CLOSED and r["table_mm"] > 10 and
                            r.get("cycle_with_ack_ms", r["cycle_ms"]) < 50 for r in rows))
        self.assertEqual([r["index"] for r in rows if "ack_ms" in r], [BASELINE-1])
        self.assertTrue(any(r["mode"] == 100 and r["moving"] == 1 for r in rows[BASELINE:]))
        self.assertTrue(all(r["mode"] == 103 and r["moving"] == 0 for r in rows[-5:]))
        self.assertEqual(after["cabinet"]["queue"], 0)
        self.assertEqual(after["feedback"]["samples"], 40)
        samples = [start, *(r["q_deg"] for r in rows)]
        for row in (trial["end_readback"], after["feedback"]["last"]):
            self.assertEqual((row["mode"], row["moving"], row["gripper"]), (103, 0, CLOSED))
            for key in ("q_deg", "target_deg"):
                np.testing.assert_allclose(row[key], goal, atol=.01, rtol=0)
            samples.append(row["q_deg"])
        np.testing.assert_allclose(np.asarray(samples)[:,:5]-start[:5], 0, atol=.003)
        models = right_models(self.stage, trial["controller_dh"])
        check_path(models, [[*q, plan["gap_mm"]] for q in samples])

    def test_changed_goal(self):
        robot = Mock(self.stage)
        loop = Loop(robot)
        loop.goal = lambda q: q+.1
        with self.assertRaisesRegex(ValueError, "ROS goal"):
            loop.run()
        self.assertIsNone(robot.goal)

    def test_signature_and_no_resend(self):
        reader = Stub()
        reader.sdk.cr_move_joint.return_value = 0
        q = START.copy()
        q[5] += STEP
        origin = np.array([[*START,.00005]])
        guard = Stub(index=BASELINE, attempted=True, failed=False, origin=origin,
                     previous=origin, end=np.array([[*q,.00005]]))
        drive = Drive(reader, guard)
        drive.submit(q)
        _, p, block = reader.sdk.cr_move_joint.call_args.args
        np.testing.assert_allclose(p.jointpos[:], q)
        self.assertEqual((block,p.coordinateType,p.tcpID,p.pointTransType,p.motiontriggerMode),
                         (0,1,-1,0,1))
        self.assertEqual(p.speed[:], [SPEED]*6)
        self.assertEqual(p.acc[:], [ACC]*6)
        with self.assertRaises(ValueError):
            drive.submit(q)
        reader.sdk.cr_move_joint.assert_called_once()

    def test_refuse_without_site(self):
        with self.assertRaisesRegex(ValueError,"site"):
            run("trial")
        with self.assertRaisesRegex(ValueError,"site"):
            run("lift")
        with self.assertRaisesRegex(ValueError,"site"):
            run("final-lift")
        with self.assertRaisesRegex(ValueError,"unknown"):
            run("invalid", site_verified=True)

    def test_lift_vertical_only(self):
        robot = MockLift(self.stage)
        rows = Loop(robot).run()
        self.assertEqual(robot.stops, 0)
        self.assertEqual(robot.summary["checked_segments"], 120)
        self.assertGreater(robot.summary["envelope_table_mm"], 10.)
        np.testing.assert_allclose(rows[-1]["tip_delta_mm"], [0,0,30], atol=.001)
        self.assertLess(max(r["angle_error_deg"] for r in rows), .001)
        self.assertEqual(robot.guard.settled, 5)
        with self.assertRaisesRegex(ValueError, "approved lift start"):
            prepare_lift(self.stage, dict(robot.record,q_deg=robot.goal.tolist()),robot.status)
        with self.assertRaisesRegex(ValueError, "lift exceeds"):
            robot.status["limits"][1][0][1] = 40.
            prepare_lift(self.stage, robot.record, robot.status)

    def test_lift_sdk_with_test_double(self):
        robot = MockLift(self.stage)
        g = robot.guard
        reader = Stub()
        reader.sdk.cr_move_line.return_value = 0
        g.attempted, g.index = True, BASELINE
        drive = LiftDrive(reader,g)
        goal = g.end[0,:6]
        # A fixture never has a live reader.
        with self.assertRaisesRegex(ValueError,"unverified"):
            drive.submit(goal)
        g.reader = reader
        pose = g.target_tcp.copy()
        g.target_tcp[:3] = g.start_tcp[:3]+[0,0,30]
        with self.assertRaisesRegex(ValueError,"unverified"):
            drive.submit(goal)
        g.target_tcp[:] = pose
        drive.submit(goal)
        with self.assertRaisesRegex(ValueError,"repeated"):
            drive.submit(goal)
        reader.sdk.cr_move_line.assert_called_once()
        reader.sdk.cr_move_joint.assert_not_called()
        _, p, block = reader.sdk.cr_move_line.call_args.args
        self.assertEqual((p.coordinateType,p.tcpID,p.motiontriggerMode,p.pointTransType,block),
                         (0,-1,1,0,0))
        np.testing.assert_allclose(p.pose[:],pose)
        np.testing.assert_allclose(np.subtract(p.pose[:],g.start_tcp),
                                   [-29.98900828,0,-.81202362,0,0,0],atol=1e-7)
        self.assertEqual(p.speed[:], [15.]*6)
        self.assertEqual(p.acc[:], [30.]*6)

    def test_lift_faults_stop_once(self):
        for bad in ("wrong_rotation","reverse","jump","stall","lost_grip","premature_end"):
            robot = MockLift(self.stage)
            read = robot.read
            def faulty():
                if bad == "stall" and robot.steps == 5:
                    robot.steps -= 1
                if robot.steps == 10:
                    robot.steps += {"reverse":-2,"jump":4}.get(bad,0)
                row = read()
                if robot.steps == 11:
                    if bad == "wrong_rotation":
                        row["tcp_mm_deg"][4] += 1
                    if bad == "lost_grip":
                        row["gripper"] = None
                    if bad == "premature_end":
                        row.update(mode=103,moving=0)
                return row
            robot.read = faulty
            with self.subTest(bad=bad), self.assertRaises((ValueError,TimeoutError)):
                Loop(robot).run()
            self.assertEqual(robot.stops,1)
            with self.assertRaisesRegex(ValueError,"already used"):
                Loop(robot).run()

    def test_distinct_start_and_same_absolute_target(self):
        first, last = MockLift(self.stage), MockLift(self.stage, stop=1)
        with self.assertRaisesRegex(ValueError,"approved lift"):
            prepare_lift(self.stage, first.record, first.status, stop=1)
        np.testing.assert_allclose(first.summary["goal_tip_mm"],last.summary["goal_tip_mm"],atol=1e-7)
        g = last.guard
        self.assertLess(np.linalg.norm(g.displacement[:2]),.01)
        self.assertAlmostEqual(g.displacement[2],20.38921,places=4)
        self.assertAlmostEqual(Loop(last).run()[-1]["tip_delta_mm"][2],20.38921,places=4)
        self.assertEqual(last.stops,0)

    def test_recorded_lift_stop_and_new_schedule(self):
        folder = Path(__file__).with_name("validation")
        trial = json.loads((folder/"lift_trial.json").read_text())
        stop = json.loads((folder/"lift_after_stop.json").read_text())
        check = json.loads((folder/"final_check.json").read_text())
        self.assertEqual(trial["motion_requests"],1)
        self.assertEqual(trial["blocked"],["late safety check"])
        self.assertTrue(trial["stop_confirmed"])
        self.assertGreaterEqual(trial["feedback"][-1]["cycle_ms"],50)
        self.assertEqual((stop["status"]["mode"],stop["status"]["moving"],
                          stop["status"]["queue"]),(103,0,0))
        models = right_models(self.stage,trial["controller_dh"])
        positions = [[*r["q_deg"],.05] for r in trial["feedback"]]
        check_path(models,positions+[[*stop["q_deg"],.05]])
        self.assertEqual(check["motion_requests"],0)
        rows = check["feedback"]
        self.assertEqual(len(rows),260)
        for prev, row in zip(rows[BASELINE-2:],rows[BASELINE-1:]):
            self.assertLess(prev["received"],row["bus_requested"])
            self.assertLessEqual(row["bus_received"],row["started"])
            self.assertLess(max(row["bus_age_ms"],row["cycle_ms"]),50)

    def test_lift_feedback_boxes_on_both_motion_records(self):
        folder = Path(__file__).with_name("validation")
        for stop,name in enumerate(("lift_trial","final_lift")):
            record = json.loads((folder/(name+".json")).read_text())
            g = MockLift(self.stage, stop=stop).guard
            self.assertGreater(g.floors.min(),10)
            rows = record["feedback"][:]
            if record["last_received"]["index"] == len(rows):
                rows.append(record["last_received"])
            for row in rows:
                point = g.origin.copy()
                point[0,:6] = row["q_deg"]
                result = g.track(row,point)
                self.assertGreater(result["table_mm"],10.)
                for model in g.models:
                    model.segment(g.previous,point,"offline measured interpolation")
                g.previous = point
        last = MockLift(self.stage,stop=2)
        self.assertAlmostEqual(last.guard.displacement[2],18.800957,places=4)
        self.assertAlmostEqual(Loop(last).run()[-1]["tip_delta_mm"][2],18.800957,places=4)

    def test_feedback_bounds_reject_unchecked_previous_point(self):
        robot = MockLift(self.stage,stop=2)
        g = robot.guard
        g.previous = g.origin.copy()
        g.previous[0,2] += .2
        with self.assertRaisesRegex(ValueError,"feedback envelope"):
            g.track(robot.read(),g.origin)

    def test_stop_operation_overrides_normal_registers(self):
        record, status = fixture()
        status["bus"]["operate"] = 1
        record.update(q_deg=START.tolist(), gripper_bus=[status["bus"]]*2)
        self.assertEqual(record["gripper"], [CLOSED]*2)
        with self.assertRaisesRegex(ValueError, "Modbus"):
            prepare(self.stage, record, status, live=True)

    def test_final_read_failure(self):
        robot = Mock(self.stage)
        robot.verify_endpoint = Stub(side_effect=ValueError("bad final read"))
        with self.assertRaisesRegex(ValueError,"bad final read"):
            Loop(robot).run()
        self.assertEqual(robot.stops, 1)

    def test_bad_status(self):
        record, status = fixture()
        for key in ("cabinet","mode","moving","queue","lua","speed"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                prepare(self.stage, record, dict(status, **{key:99}), live=False)
        status["limits"][0][2][2] = 5.
        with self.assertRaisesRegex(ValueError,"limits"):
            prepare(self.stage, record, status, live=False)

    def test_bad_calibration_and_gripper(self):
        record, status = fixture()
        for bad in (dict(tool="TCP_2"),dict(offset=[1.]*6),dict(dh=[0.]*30),
                    dict(gripper=[dict.fromkeys(CLOSED,0)]*2),dict(gripper=[None,None]),
                    dict(gripper_bus=[status["bus"],dict(status["bus"], slave=2)]),
                    dict(gripper_bus=[dict(status["bus"], port=0)]*2),
                    dict(gripper_bus=[dict(status["bus"], operate=1)]*2)):
            self.assertTrue(pose_issues(dict(record, **bad)))
        self.assertTrue(pose_issues(record,live=True))
        with self.assertRaisesRegex(ValueError,"approved start"):
            prepare(self.stage, dict(record, gripper_bus=[status["bus"]]*2), status, live=True)

    def test_low_pose(self):
        _, status = fixture()
        low = json.loads((ROOT/"poses/P1.json").read_text())
        with self.assertRaisesRegex(ClearanceError, "table"):
            prepare(self.stage, low, status, live=False)

    def test_feedback_latch_and_stop(self):
        for fault in (dict(gripper=None),dict(bus=None),dict(mode=112),dict(moving=3),
                      dict(speed=100),dict(index=1),dict(started=0),dict(received=99),
                      dict(tcp_mm_deg=[0.]*6),dict(q_deg=[np.nan]*6),
                      dict(q_deg=[53.947,-39.194,99.715,306.16,35.656,-101.])):
            robot = Mock(self.stage)
            loop = Loop(robot, **fault)
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                loop.run()
            self.assertEqual(robot.stops, 1)
            with self.assertRaisesRegex(ValueError, "already used"):
                loop.run()
            self.assertEqual(robot.stops, 1)
        robot = Mock(self.stage)
        with self.assertRaises(ValueError):
            Loop(robot,when=0,gripper=None).run()
        self.assertIsNone(robot.goal)
        self.assertEqual(robot.stops, 0)

    def test_no_recovery_after_slow_baseline(self):
        robot = Mock(self.stage)
        loop = Loop(robot)
        read = loop.frame

        def slow(i, deadline, target):
            frame = read(i, deadline, target)
            if i == BASELINE-1:
                loop.t += .025
            return frame

        loop.frame = slow
        with self.assertRaisesRegex(TimeoutError, "insufficient time"):
            loop.run()
        self.assertIsNone(robot.goal)
        with self.assertRaisesRegex(ValueError, "already used"):
            loop.run()

    def test_prefetched_bus_and_rpc_deadlines(self):
        for delay, stale, expected in ((.02339, False, "settled"), (.032, False, "late"),
                                       (.02339, True, "stale")):
            robot = Mock(self.stage)
            loop = Loop(robot)
            before = loop.frame
            request = robot.submit
            sample = {}

            def sample_bus():
                sample["bus_requested"] = loop.t-(.06 if stale else 0.)
                loop.t += .010
                sample["bus_received"] = loop.t

            def frame(i, deadline, target):
                row = before(i, deadline, target)
                if i == BASELINE-1:
                    row.update(sample)
                    loop.t += .008
                return row

            def submit(goal):
                request(goal)
                loop.t += delay

            loop.frame, robot.submit = frame, submit
            def trial():
                return execute(loop, robot.guard, robot, clock=lambda: loop.t, sleep=loop.sleep,
                               sample_bus=sample_bus)
            with self.subTest(expected=expected):
                if expected == "settled":
                    result = trial()
                    self.assertAlmostEqual(result[BASELINE-1]["cycle_with_ack_ms"], 43.39)
                else:
                    with self.assertRaisesRegex(TimeoutError, expected):
                        trial()
                    self.assertEqual(robot.stops, 0 if stale else 1)
                    self.assertEqual(robot.goal is None, stale)

    def test_send_and_stop_timeout(self):
        robot = Mock(self.stage)
        robot.submit = Stub(side_effect=TimeoutError("ack lost"))
        robot.stop_and_verify = Stub(side_effect=TimeoutError("lost stop"))
        with self.assertRaisesRegex(RuntimeError,"STOP UNCONFIRMED"):
            Loop(robot).run()
        robot.submit.assert_called_once()
        robot.stop_and_verify.assert_called_once()

    def test_never_reached(self):
        robot = Mock(self.stage)
        robot.submit = Stub()
        with self.assertRaisesRegex(TimeoutError,"no forward"):
            Loop(robot).run()
        self.assertEqual(robot.stops,1)

    def test_rpc_mode_scoped_to_one_motion(self):
        robot = Mock(self.stage)
        with self.assertRaisesRegex(ValueError, "unexpected jog"):
            Loop(robot, when=BASELINE-1, mode=100, moving=1).run()
        self.assertIsNone(robot.goal)
        for fault in (dict(when=BASELINE+20,mode=100,moving=1),
                      dict(mode=109,moving=1), dict(mode=103,moving=0)):
            robot = Mock(self.stage)
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                Loop(robot, **fault).run()
            self.assertEqual(robot.stops,1)

    def test_wrong_axis_or_reverse(self):
        for j in range(6):
            robot = Mock(self.stage)
            bad = robot.guard.origin[0,:6].copy()
            bad[j] -= .005
            with self.subTest(axis=j), self.assertRaises(ValueError):
                Loop(robot, q_deg=bad.tolist()).run()
            self.assertEqual(robot.stops,1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
