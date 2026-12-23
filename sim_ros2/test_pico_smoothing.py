import unittest

import numpy as np
from scipy.spatial.transform import Rotation

from sim_ros2.pico_smoothing import PoseSmoother


def pose(x, degrees=0.):
    return [x, 0., 0., *Rotation.from_euler('z', degrees, degrees=True).as_quat()]


class PoseFilterTest(unittest.TestCase):
    def test_no_motion_or_drift_at_rest(self):
        f = PoseSmoother()
        for k in range(140):
            np.testing.assert_allclose(f.update(k*11111111, pose(.037, 154)), pose(.037, 154))

    def test_step_settles_without_overshoot_and_reset_snaps_to_new_hand(self):
        f = PoseSmoother()
        f.update(0, pose(0.))
        values = [f.update(i*11000000, pose(.205, 70)) for i in range(1, 110)]
        xs = np.array(values)[:, 0]
        self.assertTrue((np.diff(xs) >= 0.).all())
        self.assertTrue(0 < xs[3] < .1 and xs.max() <= .205)
        np.testing.assert_allclose(values[-1], pose(.205, 70), atol=1e-8)
        f.reset()
        np.testing.assert_allclose(f.update(2000000000, pose(-.3, -83)), pose(-.3, -83))

    def test_short_rotation_across_180_and_quaternion_sign(self):
        f = PoseSmoother()
        first = pose(.1, 179)
        f.update(0, first)
        opposite = first[:3]+[-x for x in first[3:]]
        np.testing.assert_allclose(f.update(11000000, opposite), first)
        q = f.update(22000000, pose(.1, -179))[3:]
        self.assertAlmostEqual(np.linalg.norm(q), 1.)
        self.assertGreater(Rotation.from_quat(q).magnitude(), np.deg2rad(179.))

    def test_device_time_and_independent_wrist(self):
        f, g = PoseSmoother(), PoseSmoother()
        for obj in (f, g):
            obj.update(0, pose(0))
        a = f.update(10000000, pose(.001, 90))
        b = g.update(10000000, pose(.2, 90))
        np.testing.assert_allclose(a[3:], b[3:])
        with self.assertRaises(ValueError):
            f.update(10000000, pose(0.))
        self.assertGreater(f.update(30000000, pose(.001))[0], a[0])


if __name__ == '__main__':
    unittest.main()
