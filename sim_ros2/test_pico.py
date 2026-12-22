"""Offline PICO control tests. Run with python3 -B -m unittest sim_ros2.test_pico."""
import json
from pathlib import Path
import tempfile
import unittest

from sim_ros2.pico_input import (Clutch, FrameReader, RoundWriter, SIDES, STALE_NS,
                                 decode, right_clip, round_dir, validate)


class ClutchTests(unittest.TestCase):
    def test_panel_sim_reset_then_next_session(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root = Path(tmp)
            writer = RoundWriter(root)
            sim = round_dir(root, 1)
            for folder in (sim, round_dir(sim,1), round_dir(root,2)):
                folder.mkdir()
                writer.feed("server connect", 1)
                self.assertEqual(writer.out,folder)

    def test_sim_preserves_tracking_breaks_for_the_session(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root = Path(tmp)
            (root/"sim.ready").touch()
            (root/"sim.input").touch()
            writer = RoundWriter(root)
            try:
                for ts, x in [(1, 0), (2, .25), (STALE_NS+3, .26), (STALE_NS+4, .27)]:
                    hand = dict(grip=1., trigger=0., pose=f"{x},0,0,0,0,0,1")
                    data = dict(Controller=dict(right=hand), timeStampNs=ts, appState=dict(focus=True))
                    writer.feed("device data"+json.dumps(dict(functionName="Tracking",
                                                               value=json.dumps(data))), ts)
                self.assertFalse((root/"receiver.error").exists())
                rows = [json.loads(s) for s in (root/"buttons.jsonl").read_text().splitlines()]
                self.assertEqual(len(rows), 4)
                self.assertEqual(right_clip(rows, simulation=True), rows)
                with self.assertRaisesRegex(ValueError, "250.0 mm"):
                    right_clip(rows)
                with self.assertRaisesRegex(ValueError, "Interrupted"):
                    validate(rows[2], rows[1], live=True)
            finally:
                writer.close()

    def test_joint_limit_requires_release_and_fresh_grip(self):
        hand = Clutch()
        hand.update(0., .5, 72.)
        hand.update(1., .5, 72.)
        self.assertEqual(hand.mode, "FOLLOW")
        hand.require_regrip(4)
        for grip, trigger, mode in [(1., 1., "RELEASE"), (.4, 0., "RELEASE"),
                                    (.2, 0., "HOLD"), (.5, .5, "HOLD")]:
            hand.update(grip, trigger, 72.)
            self.assertEqual((hand.mode, hand.limit_joint), (mode, 4))
            self.assertEqual(hand.target_mm(72., .05), 72.)
        hand.update(.9, 1., 72.)
        self.assertEqual((hand.mode, hand.limit_joint), ("MATCH", None))
        self.assertEqual(hand.target_mm(72., .05), 72.)
        hand.update(1., .5, 72.)
        self.assertEqual(hand.mode, "FOLLOW")

    def test_reset_requires_new_folder_and_fresh_release(self):
        def packet(ts, grip):
            hand = dict(grip=grip, trigger=1., pose="0,0,0,0,0,0,1")
            data = dict(Controller=dict(right=hand), timeStampNs=ts, appState=dict(focus=True))
            return "device data"+json.dumps(dict(functionName="Tracking", value=json.dumps(data)))
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root = Path(tmp)
            writer = RoundWriter(root)
            try:
                (root/"sim.ready").touch()
                writer.feed(packet(1, 0), 1)
                writer.feed(packet(1, 0), 2)
                self.assertTrue((root/"receiver.error").exists())
                writer.feed(packet(3, 1), 3)
                self.assertEqual(len((root/"buttons.jsonl").read_text().splitlines()), 1)
                new = round_dir(root, 1)
                new.mkdir()
                writer.feed(packet(4, 0), 4)
                self.assertFalse((new/"buttons.jsonl").exists())
                (new/"sim.ready").touch()
                a = Clutch()
                for k, grip, mode in [(5, 1, "RELEASE"), (6, 0, "HOLD"), (7, 1, "FOLLOW")]:
                    writer.feed(packet(k, grip), k)
                    frame = json.loads((new/"buttons.jsonl").read_text().splitlines()[-1])
                    a.update(*frame[3:5], .05)
                    self.assertEqual(a.mode, mode)
                self.assertEqual(len((new/"buttons.jsonl").read_text().splitlines()), 3)
            finally:
                writer.close()

    def test_disconnected_device_is_an_input_gap(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root = Path(tmp)
            (root/"sim.ready").touch()
            (root/"cycle.input").touch()
            writer = RoundWriter(root)
            def packet(ts):
                hand = dict(grip=0., trigger=1., pose="0,0,0,0,0,0,1")
                data = dict(Controller=dict(right=hand), timeStampNs=ts,
                            appState=dict(focus=True))
                return "device data"+json.dumps(dict(functionName="Tracking", value=json.dumps(data)))
            try:
                writer.feed(packet(1), 1)
                writer.feed("server disconnect", 2)
                self.assertFalse((root/"receiver.error").exists())
                writer.feed(packet(10), 10)
                self.assertEqual(len((root/"buttons.jsonl").read_text().splitlines()), 2)
            finally:
                writer.close()

    def test_split_frames(self):
        row = [352886134613056, 1797235794255077120, True, 0., 0., 1., .125]
        line = (json.dumps(row)+"\n").encode()
        for i in range(len(line)):
            reader = FrameReader()
            self.assertEqual(reader.feed(line[:i]), [])
            self.assertEqual(reader.feed(line[i:]+line), [row, row])
        with self.assertRaises(ValueError):
            FrameReader().feed(b"[broken]\n")

    def test_proportional(self):
        a = Clutch()
        a.update(0, 0, 145)
        a.update(1, 0, 145)
        for trigger, want in [(0, 145), (.25, 108.7625), (.5, 72.525), (1, .05)]:
            a.update(1, trigger, 145)
            self.assertAlmostEqual(a.request_mm, want)
        self.assertEqual(a.target_mm(145, .05), 139)
        a.update(1, 0, 50)
        self.assertEqual(a.target_mm(50, .05), 56)

    def test_start_pressed_release_match_and_hold(self):
        a = Clutch()
        for grip, trigger, result in [(1, .5, "RELEASE"), (0, 1, "HOLD"),
                                       (.9, 0, "MATCH"), (.8, .5, "FOLLOW"),
                                       (.4, .6, "FOLLOW"), (.25, 0, "HOLD")]:
            a.update(grip, trigger, 72)
            self.assertEqual(a.mode, result)
            if result != "FOLLOW":
                self.assertEqual(a.target_mm(72, .05), 72)

    def test_reject_stale_bad_or_out_of_order(self):
        pose = [0,0,0,0,0,0,1]
        last = [1, 1, True, 0, 0, pose]
        for i, field in [(0, 1), (1, 1), (0, STALE_NS+1), (1, STALE_NS+1),
                         (2, False), (3, -1), (4, float("nan")), (4, 1.01), (3, True)]:
            row = [2, 2, True, 0, 0, pose]
            row[i] = field
            with self.subTest(i=i, field=field), self.assertRaises(ValueError):
                validate(row, last, live=True)

    def test_only_right_controller(self):
        hands = {s: dict(grip=i, trigger=.5, pose="0,0,0,0,0,0,1") for i,s in enumerate(SIDES)}
        def packet():
            value = dict(Controller=hands, timeStampNs=99, appState=dict(focus=True))
            return "device data"+json.dumps(dict(functionName="Tracking", value=json.dumps(value)))
        pose = [0,0,0,0,0,0,1]
        self.assertEqual(decode(packet(), 88), [88,99,True,0,.5,pose])
        hands["left"] = {"pose": "untracked"}
        self.assertEqual(decode(packet(), 88), [88,99,True,0,.5,pose])
        hands["right"]["pose"] = "0,0,0,0,0,0,0"
        with self.assertRaises(ValueError):
            decode(packet(), 88)
        del hands["right"]
        with self.assertRaises(KeyError):
            decode(packet(), 88)

    def test_pose_and_archive_formats(self):
        pose = [0,0,0,0,0,0,1]
        dual = [[k,k,True,1,.5,0,0] for k in (1,2)]
        old = [1,1,True,0,0]
        self.assertEqual(right_clip(dual)[0], old)
        self.assertEqual(right_clip([r+[pose,pose] for r in dual])[0], old+[pose])
        live = [2,2,True,0,0,pose]
        validate(old)
        validate(live, live=True)
        with self.assertRaises(ValueError):
            validate(old, live=True)
        with self.assertRaises(ValueError):
            validate(live, old)
        for bad in [pose[:6], [0]*7, [float("nan")]+pose[1:], pose[:6]+[True]]:
            with self.assertRaises(ValueError):
                validate(live[:-1]+[bad], live=True)

    def test_sign_equivalence_and_tracking_jumps(self):
        pose = [0,0,0,0,0,0,1]
        last = [1,1,True,1,0,pose]
        row = [2,2,True,1,0,pose[:6]+[-1]]
        validate(row, last, live=True)
        for jump in [[.2]+pose[1:], [0,0,0,1,0,0,0]]:
            with self.assertRaises(ValueError):
                validate(row[:5]+[jump], last, live=True)
