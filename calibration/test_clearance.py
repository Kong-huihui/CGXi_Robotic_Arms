"""No robot connection. Run with bash calibration/offline.sh --test-clearance."""
import hashlib
import json
import unittest

import numpy as np
from pxr import Usd
from scipy.spatial.transform import Rotation

from clearance import (ROOT, SCENE, Workcell, ClearanceError, check_path, check_stationary,
                       read_pose, track_frames)
from g6_clearance import policy_point, next_point, TABLE_MARGIN, PAIR_MARGIN


class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stage = Usd.Stage.Open(str(SCENE))
        cls.model = Workcell(cls.stage)
        cls.home = np.zeros((2, 7))
        cls.home[:, -1] = .145

    def test_table_between_clear_endpoints(self):
        other = self.home.copy()
        other[1, :2] = [30, 160]
        for point in (self.home, other):
            self.model.segment(point, point)
        with self.assertRaisesRegex(ClearanceError, "vs table"):
            self.model.segment(self.home, other)

    def test_elbow_low_with_both_fingers_high(self):
        point = self.home.copy()
        point[1, :2] = [-135, -115]
        w = self.model
        table, _ = w.distances(*w.boxes(w.forward(w.angles(point))))
        # Preserve the original four body checks and include both R43 carriers.
        fingers = [i for i, owner in enumerate(w.owners)
                   if owner in (9, 11) or (owner in (8, 10) and not w.labels[i].endswith("/R43"))]
        self.assertGreaterEqual(len(fingers), 4)
        self.assertGreater(table[1, fingers].min(), .2)
        with self.assertRaisesRegex(ClearanceError, "Right/G6_link3 vs table"):
            w.segment(point, point)

    def test_finger_motion_clears_new_table_margin(self):
        opened = self.home.copy()
        opened[1, :2] = [10, 38]
        closed = opened.copy()
        closed[1, -1] = .00005
        # The closed pad is 17.28 mm above the table.
        self.model.segment(opened, closed)

    def test_finger_motion_alone(self):
        opened = self.home.copy()
        opened[1, :2] = [10, 41]
        closed = opened.copy()
        closed[1, -1] = .00005
        # Both endpoints clear 10 mm, but the swinging pad dips below it.
        self.model.segment(opened, opened)
        self.model.segment(closed, closed)
        with self.assertRaisesRegex(ClearanceError, "Pad vs table"):
            self.model.segment(opened, closed)

    def test_opposite_arm_and_camera(self):
        left = self.home.copy()
        left[0, 1] = -90.
        with self.assertRaisesRegex(ClearanceError, "Left/.* vs Right/"):
            self.model.segment(self.home, left)
        left[0, :2] = [40, -45]
        with self.assertRaisesRegex(ClearanceError, "WristCameraMount"):
            self.model.segment(self.home, left)

    def test_feedback_forecasts_closing_before_breach(self):
        w = Workcell(self.stage)
        frames = w.forward(w.angles(self.home))
        quat = Rotation.from_matrix(frames[..., :3,:3].reshape(-1,3,3)).as_quat()
        poses = np.concatenate([frames[..., :3,3], quat.reshape(2,-1,4)], axis=2)
        # The measured envelope still clears the table by 13 mm, approaching
        # at 1 mm per physics step. The one-frame forecast must stop it.
        table, _ = w.distances(*w.boxes(frames))
        poses[1, 9, 2] -= table[1, w.owners.index(9)] - .014
        self.assertAlmostEqual(w.feedback(poses)[0], .014)
        poses[1, 9, 2] -= .001
        with self.assertRaisesRegex(ClearanceError, "forecast.*table"):
            w.feedback(poses)

    def test_table_and_arm_margins_are_independent(self):
        self.assertEqual(TABLE_MARGIN, .010)
        self.assertEqual(PAIR_MARGIN, .020)
        def require(table, arms):
            self.model._require(np.array([[table], [.5]]), np.array([[arms]]), "test")
        require(.010001, .020001)
        with self.assertRaisesRegex(ClearanceError, "vs table"):
            require(.010, .03)
        with self.assertRaisesRegex(ClearanceError, "Left/.* vs Right/"):
            require(.015, .015)

    def test_margins_invalid_and_feedback(self):
        w = self.model
        for a, b in ((TABLE_MARGIN, .5), (.5, PAIR_MARGIN)):
            with self.assertRaises(ClearanceError):
                w._require(np.array([[a], [.5]]), np.array([[b]]), "test")
        for bad in (float("nan"), float("inf"), -.02, 145.):
            point = self.home.copy()
            point[0, 6] = bad
            with self.assertRaises(ClearanceError):
                w.segment(self.home, point)
        frames = w.forward(w.angles(self.home))
        quat = Rotation.from_matrix(frames[..., :3,:3].reshape(-1,3,3)).as_quat()
        poses = np.concatenate([frames[..., :3,3], quat.reshape(2,-1,4)], axis=2)
        w.feedback(poses)
        poses[1, 9, 2] = .8
        with self.assertRaisesRegex(ClearanceError, "feedback.*table"):
            w.feedback(poses)
        poses[1, 9, 2] = np.nan
        with self.assertRaises(ClearanceError):
            w.feedback(poses)

    def test_calibrated_single_arm(self):
        for i in range(1, 7):
            record = json.loads((ROOT/"poses"/f"P{i}.json").read_text())
            models, point, _ = read_pose(self.stage, record)
            rows = np.repeat(point, 2, axis=0)
            rows[:, -1] *= 1000
            if i == 5:
                check_path(models, rows)
            else:
                with self.assertRaisesRegex(ClearanceError, "table"):
                    check_path(models, rows)

    def test_folded_right_arm(self):
        record = json.loads((ROOT/"poses/P6.json").read_text())
        models, _, _ = read_pose(self.stage, record)
        hover = [38.557, -33.440, 156.312, 242.115, 51.053, -98.144, .05]
        for model in models:
            with self.assertRaisesRegex(ClearanceError, "self clearance.*link2.*AG105"):
                check_path([model], [hover, hover])

    def test_stationary_feedback(self):
        record = json.loads((ROOT/"inspection/20261213_143903_814928.json").read_text())
        def replay(n=40, **fault):
            def stream():
                yield "POSE_REF=" + json.dumps(record)
                for i in range(n):
                    row = dict(index=i, started=i*.05, received=i*.05+.018,
                               q_deg=record["q_deg"], gripper=record["gripper"][-1])
                    if i == 1:
                        row.update(fault)
                    yield "POSE_FRAME=" + json.dumps(row)
            ticks = iter(i*.05+.02 for i in range(n))
            return check_stationary(self.stage, stream(), lambda: next(ticks))
        result = replay()
        self.assertEqual(result["samples"], 40)
        self.assertAlmostEqual(result["sampled_table_min_mm"], 83.45, places=2)
        for fault, message in ((dict(n=2), "Incomplete"), (dict(index=3), "unordered"),
                               (dict(started=.019), "stale"), (dict(gripper=None), "gripper"),
                               (dict(q_deg=[float("nan")]*6), "invalid joint"),
                               (dict(q_deg=[record["q_deg"][0]+.1, *record["q_deg"][1:]]),
                                "tracking error")):
            with self.subTest(fault=fault), self.assertRaisesRegex(ValueError, message):
                replay(**fault)
        low = json.loads((ROOT/"poses/P6.json").read_text())
        with self.assertRaisesRegex(ClearanceError, "vs table"):
            replay(q_deg=low["q_deg"])

    def test_motion_tracking_and_latch(self):
        record = json.loads((ROOT/"inspection/20261213_143903_814928.json").read_text())
        models, initial, _ = read_pose(self.stage, record)
        grip = record["gripper"][-1]
        plan = np.tile(np.r_[initial[0,:6], initial[0,6]*1000], (4, 1))
        plan[:, 0] += np.arange(4)*.1
        frames = [dict(index=i, started=i*.05, received=i*.05+.018,
                       q_deg=p[:6].copy(), gripper=grip.copy()) for i,p in enumerate(plan)]
        def run(rows=plan, observations=frames):
            times = iter(i*.05+.02 for i in range(4))
            return track_frames(models, initial, grip, rows, observations, tolerance_deg=.02,
                                clock=lambda: next(times))
        self.assertEqual([f.next_index for f in run()], [1, 2, 3, None])
        for observations, cause in (
            (frames[:1]+frames[2:], "unordered"),
            (frames[:1], "incomplete"),
            (frames[:1]+[dict(frames[1], q_deg=frames[0]["q_deg"])]+frames[2:], "tracking error"),
            (frames[:1]+[dict(frames[1], gripper={})]+frames[2:], "gripper"),
        ):
            with self.subTest(cause=cause):
                check = run(observations=observations)
                self.assertEqual(next(check).next_index, 1)
                with self.assertRaisesRegex(ValueError, cause):
                    next(check)
                with self.assertRaises(StopIteration):
                    next(check)
        bad = plan.copy()
        bad[-1,:6] = json.loads((ROOT/"poses/P6.json").read_text())["q_deg"]
        with self.assertRaisesRegex(ClearanceError, "vs table"):
            next(run(rows=bad))
        for i,j in ((0,0), (-1,6)):
            bad = plan.copy()
            bad[i,j] += 1
            with self.assertRaisesRegex(ValueError, "measured start"):
                next(run(rows=bad))

    def test_recorded_vla(self):
        # Regression against the saved predictions, with the simulator's speed cap.
        limits = np.broadcast_to([[-360,360],[-360,360],[-165,165],[-360,360],
                                  [-360,360],[-360,360]], (2,6,2))
        with self.assertRaises(ClearanceError):
            policy_point(np.full(14, np.inf), limits)
        directory = ROOT.parent/"vla/runs/rollout"
        expected = {"42774d1e96dc": None, "50ba0855edf5": 321,
                    "e56bd01a7ed4": None, "6a0eae610877": 317}
        for i in range(16, 20):
            path = directory/f"episode_{i}.npz"
            if not path.exists():
                self.skipTest("local VLA recordings unavailable")
            start = self.home
            rejected = None
            with np.load(path) as episode:
                for j, raw in enumerate(episode["prediction"], 1):
                    goal = policy_point(raw, limits)
                    end = next_point(start, goal, 38./20.)
                    try:
                        self.model.segment(start, end)
                    except ClearanceError as exc:
                        rejected = j
                        print(path.stem, "rejected point", j, exc)
                        break
                    start = end
                else:
                    print(path.stem, "clear through point", j)
            # A later live rollout can legitimately produce different predictions.
            digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
            if digest in expected:
                self.assertEqual(rejected, expected[digest])


if __name__ == "__main__":
    unittest.main(verbosity=2)
