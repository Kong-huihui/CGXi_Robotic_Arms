"""Small deterministic Jacobians exercise the directional regularizer."""
import unittest

import numpy as np

from sim_ros2.official.replay.conditioning import adjust, LENGTH


class Example:
    def __init__(self, sigma=.025, gap=.15):
        self.sigma = sigma
        self.gap = gap

    def jacobian(self, q, tip):
        # Known weak combination of J1 and J5. Moving J1 positive improves it.
        v = np.eye(6)
        v[[0, 4], :] = np.array([[1., 0., 0., 0., -1., 0.],
                                 [1., 0., 0., 0., 1., 0.]]) / np.sqrt(2.)
        j = np.diag([self.sigma + .04*q[0], .4, .3, .5, self.sigma+self.gap, .6]) @ v
        j[3:] /= LENGTH
        return j


class Conditioning(unittest.TestCase):
    origin = np.zeros(6)
    loss = np.array([-.04, .01, 0., 0., .04, 0.])

    def test_weak_component_only(self):
        out = adjust(Example(), 'tip', self.origin, self.loss)
        self.assertTrue(self.loss[0] < out[0] < 0.)
        self.assertAlmostEqual(out[0], -out[4])
        self.assertEqual(out[1], self.loss[1])

    def test_no_drift_or_opposition_to_escape(self):
        for step in (self.origin, -self.loss):
            np.testing.assert_array_equal(adjust(Example(), 'tip', self.origin, step), step)

    def test_unambiguous_direction_required(self):
        for kin in (Example(gap=0.), Example(sigma=.10)):
            np.testing.assert_allclose(adjust(kin, 'tip', self.origin, self.loss), self.loss)

    def test_base_step_never_reverses_or_grows(self):
        rng = np.random.default_rng(5)
        for step in rng.normal(size=(200, 6))*.04:
            out = adjust(Example(), 'tip', self.origin, step)
            self.assertTrue(0. <= out[0]/step[0] <= 1.+1e-12)
            self.assertLessEqual(np.linalg.norm(out), np.linalg.norm(step)+1e-12)


if __name__ == '__main__':
    unittest.main()
