"""Offline regression tests. Use the same USD runtime as the benchmark."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import numpy as np
from pxr import Usd
from scipy.spatial.transform import Rotation

from clearance import SCENE
from pico_guard import Guard
from sim_ros2.pico_right import RECORD, AXIS_CENTER
from sim_ros2.official.adapter import Planner, model_data, pose
from sim_ros2.official.evaluation import Trial, bounds, excerpt, position_lag


class PlannerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        record = json.loads(RECORD.read_text())
        cls.guard = Guard(Usd.Stage.Open(str(SCENE)), record, record['status'])
        cls.motion = cls.guard.motion
        cls.model = model_data(cls.motion, *bounds())

    def test_calibrated_forward_chain(self):
        root = ET.fromstring(self.model['urdf'])
        self.assertEqual(self.model['tip'], ET.fromstring(self.model['srdf']).find('group/chain').get('tip_link'))
        self.assertEqual(len(root.findall('link/collision')), 7)
        for q in [AXIS_CENTER, self.guard.origin[0,:6], np.zeros(6), np.array([1,34,-50,310,-15,270])]:
            t = self.motion.guard.pre[0,0].copy()
            for joint, value in zip(root.findall('joint'), [*q, 0.], strict=True):
                node = joint.find('origin')
                t = t @ pose(np.fromstring(node.get('xyz'), sep=' '),
                             Rotation.from_euler('xyz', np.fromstring(node.get('rpy'), sep=' ')))
                t = t @ pose(np.zeros(3), Rotation.from_euler('z',value,degrees=True))
            np.testing.assert_allclose(t, pose(*self.motion.tool(0,q)[:2]), atol=1e-7, rtol=0)

    def test_sim_regrip_holds_sent_joints_until_hand_changes(self):
        from unittest.mock import Mock
        from sim_ros2.official.teleop import Teleop
        from sim_ros2.pico_motion import Motion
        ctrl = Mock(guard=self.motion.guard, limits=self.motion.limits, actual=AXIS_CENTER[None])
        arm = object.__new__(Teleop)
        Motion.__init__(arm, ctrl.guard, ctrl.limits, AXIS_CENTER, self.motion.pivot_offset)
        arm.ctrl, arm.worker, arm.axes, arm.settings = ctrl, Mock(), None, self.guard.settings
        pose = [0., 0., 0., 0., 0., 0., 1.]
        arm.grip(0, pose, AXIS_CENTER)
        arm.release(0)
        self.assertIsNone(arm.worker.last_q)
        grip = [.1, .2, .3, 0., 0., 0., -1.]
        sent = AXIS_CENTER + .1
        arm.grip(0, grip, sent)
        for _ in range(20):
            _, out = arm.plan(0, grip, sent, None, .05)
            np.testing.assert_array_equal(out, sent)
        arm.worker.plan.assert_not_called()
        arm.plan(0, [.10001, *grip[1:]], sent, None, .05)
        arm.worker.plan.assert_called_once()

    def test_reference_targets(self):
        goals = excerpt(self.motion, AXIS_CENTER)
        self.assertEqual(len(goals), 52)
        p, r, _ = self.motion.tool(0, AXIS_CENTER)
        np.testing.assert_allclose(goals[0][0],p)
        self.assertLess((goals[0][1]*r.inv()).magnitude(), 1e-8)
        self.assertGreater(np.linalg.norm(goals[-1][0]-p), .15)

    def test_subframe_lag(self):
        points = [dict(target_mm=[i,0.,0.], tip_mm=[max(0., i-1.5),0.,0.]) for i in range(12)]
        self.assertEqual(position_lag(points[:1]), {})
        lag = position_lag(points)
        self.assertAlmostEqual(lag['lag_ms'], 75.)
        self.assertAlmostEqual(lag['aligned_rms_mm'], 0.)

    def test_workers_move_and_regrip(self):
        q = AXIS_CENTER.copy()
        p, rot, _ = self.motion.tool(0,q)
        with tempfile.TemporaryDirectory(dir=os.getenv('CGXI_TEST_DIR', Path(__file__).parent)) as tmp:
            for name in ['servo','placo','rmpflow']:
                t = Trial(name, self.motion, Path(tmp))
                try:
                    target = p+[0.,.01,.01],rot
                    first = t.step(q,q,target)
                    self.assertLess(np.linalg.norm(self.motion.tool(0,first)[0]-target[0]), .014)
                    t.worker.reset = True
                    second = t.step(first, first, self.motion.tool(0,first)[:2])
                    self.assertLess(max(abs(second-first)), .3)
                finally:
                    t.close()

    def test_placo_satisfies_both_step_limits_on_reversal(self):
        q = AXIS_CENTER.copy()
        p, rot, _ = self.motion.tool(0, q)
        with tempfile.TemporaryDirectory(dir=os.getenv('CGXI_TEST_DIR')) as tmp:
            trial = Trial('placo', self.motion, Path(tmp))
            try:
                first = trial.step(q, q, (p+[.06,.03,.04], rot))
                self.assertGreater(np.max(abs(first-q)), 1.)
                previous = q - np.sign(first-q) * (trial.worker.step - .5)
                cmd = trial.step(q, previous, (p+[.06,.03,.04], rot))
                self.assertTrue(np.all(abs(cmd-previous) <= trial.worker.step + 1e-5))
                self.assertTrue(np.all(abs(cmd-q) <= trial.worker.step + 1e-5))
            finally:
                trial.close()

    def test_bad_response_fails_closed(self):
        low, high, rates = bounds()
        with patch.object(Planner, '__init__', return_value=None):
            worker = Planner()
        worker.motion = self.motion
        worker.low, worker.high, worker.step = low, high, rates*.05
        worker.world_to_base = np.linalg.inv(self.motion.guard.pre[0,0])
        q = AXIS_CENTER.copy()
        target = self.motion.tool(0,q)[:2]
        for response in [dict(q=q,status=2),dict(q=q,status=5),dict(q=q+10),
                         dict(q=[0.,0.]),dict(q=[np.nan]*6),dict(q=q+400)]:
            worker.last_q = None
            worker.reset = False
            with patch.object(worker,'exchange',return_value=response):
                with self.assertRaises(ValueError):
                    worker.plan(q,target,q)


if __name__ == '__main__':
    unittest.main()
