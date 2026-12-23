"""Transport checks in a private DDS domain, no Isaac or SDK required."""
import time
import unittest
from unittest.mock import patch
import numpy as np
import rclpy
from transport import Bus

POINT = np.array([[5, -1, 2, 3, 4, 5, .145], [-7, 11, 12, 13, 14, 15, .050]])


def read():
    return dict(q_deg=list(range(6)), gap_mm=52., target_deg=[1.]*6)


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.bus = Bus([read, read])
        self.addCleanup(self.bus.close)

    def test_roundtrip(self):
        for i in range(40):
            state = self.bus.feedback(i)
            np.testing.assert_allclose(state[1], [0,1,2,3,4,5,52])
            got, trace = self.bus.exchange(i, POINT)
            np.testing.assert_allclose(got, POINT)
            self.assertEqual(trace['tick'], i)
            self.assertEqual(self.bus.arms[1].command.topic_name, '/cgxi/sim/right/trial_goal')

    def test_single_right(self):
        self.bus.close()
        single = Bus([read], ("right",))
        self.addCleanup(single.close)
        self.assertEqual([a.ns for a in single.arms], ['/cgxi/sim/right'])
        self.assertEqual(single.feedback(0).shape, (1, 7))
        got, _ = single.exchange(0, POINT[1:])
        np.testing.assert_allclose(got, POINT[1:])
        single.feedback(1)
        with self.assertRaises(ValueError):
            single.exchange(1, POINT)
        with self.assertRaises(ValueError):
            single.feedback(1)

    def test_stale_goal(self):
        self.bus.feedback(0)
        arm = self.bus.arms[1]
        send = arm.command.publish
        def stale(msg):
            send(msg)
            msg.points[0].positions[0] += .01
        with patch.object(arm.command, 'publish', stale):
            with self.assertRaisesRegex(ValueError, 'changed trial goal'):
                self.bus.exchange(0, POINT)
        self.assertEqual(self.bus.tick, 0)
        with self.assertRaises(ValueError):
            self.bus.exchange(0, POINT)

    def test_missing_gripper(self):
        self.bus.feedback(0)
        with patch.object(self.bus.arms[1].gripper, 'publish', lambda msg: None):
            with self.assertRaises(TimeoutError):
                self.bus.exchange(0, POINT)
        self.assertEqual(self.bus.tick, 0)
        with self.assertRaises(ValueError):
            self.bus.exchange(0, POINT)

    def test_bad_feedback(self):
        self.bus.arms[0].read = lambda: dict(read(), gap_mm=float('nan'))
        with self.assertRaises(ValueError):
            self.bus.feedback(0)
        with self.assertRaises(ValueError):
            self.bus.exchange(0, POINT)

    def test_out_of_order(self):
        with self.assertRaises(ValueError):
            self.bus.feedback(1)
        with self.assertRaises(ValueError):
            self.bus.feedback(0)

    def test_bad_command(self):
        self.bus.feedback(0)
        with self.assertRaises(ValueError):
            self.bus.exchange(0, POINT * np.nan)
        self.assertEqual(self.bus.tick, 0)


if __name__ == '__main__':
    rclpy.init(args=[])
    try:
        unittest.main(argv=['test_bus'], verbosity=2)
    finally:
        rclpy.shutdown()
