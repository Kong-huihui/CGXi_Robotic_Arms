"""Offline C6 motion checks using Isaac's USD Python libraries, without Kit."""
import json
import unittest

import numpy as np
from pxr import Gf, Usd
from scipy.spatial.transform import Rotation

from g6_clearance import ClearanceError, JOINTS
from sim_ros2.pico_motion import JointTargetLimit, Motion, view_heading
from sim_ros2.pico_right import (ARM, GRIP_VIEW, READY_ROTATION, READY_TIP, RECORD,
                                 metal_tips, midpoint, prepare)


class ViewMotionTests(unittest.TestCase):
    pose = [0., 0., 0., 0., 0., 0., 1.]

    @classmethod
    def setUpClass(cls):
        stage = Usd.Stage.Open("CGXi_YellowToy_Plush.usda")
        cls.guard = prepare(stage)
        cls.start = np.array(json.loads(RECORD.read_text())["q_deg"])
        joints = [stage.GetPrimAtPath(ARM+"/joints/"+name) for name in JOINTS[1:7]]
        cls.speed = np.array([j.GetAttribute("physxJoint:maxJointVelocity").Get() for j in joints])
        cls.limits = np.array([[[j.GetAttribute("physics:"+k+"Limit").Get()
                                for k in ("lower", "upper")] for j in joints]])
        links = cls.guard.forward(cls.guard.angles(np.array([[*cls.start, .00005]])))[0]
        cls.offset = np.linalg.inv(links[7]) @ np.r_[midpoint(links, metal_tips(stage)), 1.]

    def setUp(self):
        m = self.motion = Motion(self.guard, self.limits, self.start, self.offset)
        self.ready = m.solve(0, self.start, READY_TIP, READY_ROTATION)
        m.home[0] = m.tool(0, self.ready)[:2]
        eye, target = GRIP_VIEW
        self.camera = Gf.Matrix4d().SetLookAt(
            Gf.Vec3d(*eye), Gf.Vec3d(*target), Gf.Vec3d(0, 0, 1)).GetInverse()
        m.grip(0, self.pose, self.ready, view_heading(self.camera))

    def request(self, xyz, quat=(0., 0., 0., 1.)):
        m = self.motion
        q, step = m.plan(0, [*xyz, *quat], self.ready, self.speed, .05)
        self.guard.segment(np.array([[*self.ready, .00005]]), np.array([[*q, .00005]]))
        self.guard.segment(np.array([[*self.ready, .00005]]), np.array([[*step, .00005]]))
        self.assertTrue(np.all(abs(step-self.ready) <= self.speed*.05+1e-9))
        if np.all(abs(q-self.ready) <= self.speed*.05):
            np.testing.assert_array_equal(step, q)
        origin, r = m.home[0]
        p, rot, _ = m.tool(0, q)
        return p-origin, (rot*r.inv()).as_rotvec()

    def test_pick_approach_preserves_recorded_turn_and_heading(self):
        self.guard.segment(np.array([[*self.start, .00005]]),
                           np.array([[*self.ready, .00005]]), "C6 approach")
        self.assertLess(abs(self.ready[3] - self.start[3]), 180.)
        self.assertAlmostEqual(view_heading(self.camera), np.arctan2(-.670, .182))
        np.testing.assert_allclose(self.motion.home[0][0], READY_TIP, atol=1e-6)
        np.testing.assert_allclose(self.motion.home[0][1].as_matrix(),
                                   READY_ROTATION.as_matrix(), atol=1e-5)

    def test_pick_workspace(self):
        # Straight descent and representative extremes from three PICO clips.
        # Workcell translation in metres and rotation vector in degrees.
        for shift, spin in [
            ((0., 0., -.150), (0., 0., 0.)),
            ((-.240, -.090, -.070), (11., 11., 12.)),
            ((.040, -.012, 0.), (-38., -86., 19.)),
            ((-.010, -.029, -.104), (-25., 15., 2.)),
        ]:
            with self.subTest(shift=shift, spin=spin):
                previous = self.ready
                for t in np.linspace(0., 1., 21)[1:]:
                    target = READY_TIP + t * np.array(shift)
                    rotation = Rotation.from_rotvec(t * np.deg2rad(spin)) * READY_ROTATION
                    q = self.motion.solve(0, previous, target, rotation)
                    for gap in (.00005, .145):
                        self.guard.segment(np.array([[*previous, gap]]),
                                           np.array([[*q, gap]]), "pick workspace")
                    previous = q

    def test_low_pick_alignment_with_wrist_tilt(self):
        # Test absolute working heights so raising the ready pose cannot
        # hide a loss of reach at the toy. Simulated table height is 0.8 m.
        for height, pitch in ((.91, 20.), (.95, 30.)):
            center = np.array([*READY_TIP[:2], height])
            low = self.motion.solve(0, self.ready, center, READY_ROTATION)
            tilt = Rotation.from_euler("y", pitch, degrees=True) * READY_ROTATION
            for dy in (-.08, 0., .08):
                with self.subTest(height=height, dy=dy):
                    goal = self.motion.solve(0, low, center + [-.08, dy, 0.], tilt)
                    for gap in (.00005, .145):
                        middle = np.array([[*low, gap]])
                        self.guard.segment(np.array([[*self.ready, gap]]), middle, "descent")
                        self.guard.segment(middle, np.array([[*goal, gap]]), "low tilt")

    def test_screen_right_and_down_do_not_compete_for_travel(self):
        shift, _ = self.request((.08, -.10, 0.))
        right = np.array(self.camera[0])[:3]
        np.testing.assert_allclose(shift, .08*right - [0., 0., .10], atol=1e-6)

    def test_forward_and_wrist_follow_view_until_regrip(self):
        right = np.array(self.camera[0])[:3]
        shift, spin = self.request((0., 0., -.02), Rotation.from_euler("x", .1).as_quat())
        np.testing.assert_allclose(shift, .02*np.cross([0., 0., 1.], right), atol=1e-6)
        np.testing.assert_allclose(spin, .1*right, atol=1e-5)
        self.motion.release(0)
        self.motion.grip(0, self.pose, self.ready, view_heading(Gf.Matrix4d(1.)))
        np.testing.assert_allclose(self.request((.04, 0., 0.))[0], [.04, 0., 0.], atol=1e-6)

    def test_wrist_tracks_beyond_twenty_degrees(self):
        for degrees in (30., -45., 60.):
            with self.subTest(degrees=degrees):
                quat = Rotation.from_euler("y", degrees, degrees=True).as_quat()
                shift, spin = self.request((0., 0., 0.), quat)
                np.testing.assert_allclose(shift, np.zeros(3), atol=1e-6)
                np.testing.assert_allclose(spin, [0., 0., np.deg2rad(degrees)], atol=1e-5)

    def test_invalid_view(self):
        with self.assertRaises(ClearanceError):
            view_heading(Gf.Matrix4d(0.))

    def test_endpoint_half_gain_and_model_rate(self):
        from sim_ros2.endpoint_input import EndpointMotion
        planner = EndpointMotion(self.guard, self.limits, self.ready, self.offset)
        planner.grip(0, self.pose, self.ready)
        start = planner.tool(0, self.ready)[0]
        shift = np.linalg.solve(planner.axes, [0., .08, 0.])
        pose = [*shift, *self.pose[3:]]
        request, step = planner.plan(0, pose, self.ready, np.full(6, 180.), .05)
        np.testing.assert_allclose(planner.tool(0, request)[0]-start, [0., .04, 0.], atol=1e-5)
        self.assertGreater(np.max(abs(step-self.ready)), 1.24)
        np.testing.assert_allclose(step, request)
        speed = np.full(6, 20.)
        _, limited = planner.plan(0, pose, self.ready, speed, .05)
        self.assertAlmostEqual(np.max(abs(limited-self.ready)), 1.)

    def test_only_converged_joint_overtravel_can_be_held(self):
        q = self.ready.copy()
        q[3] = 364.
        p, r, _ = self.motion.tool(0, q)
        with self.assertRaises(JointTargetLimit) as reached:
            self.motion.solve(0, q, p, r)
        self.assertEqual(reached.exception.joint, 4)
        self.motion.limits = self.limits.copy()
        self.motion.limits[0, 3, 1] = np.nan
        with self.assertRaises(ClearanceError) as bad:
            self.motion.solve(0, q, p, r)
        self.assertNotIsInstance(bad.exception, JointTargetLimit)
