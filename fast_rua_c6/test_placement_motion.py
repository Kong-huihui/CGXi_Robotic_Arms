"""Check the 20 Hz position increments of the C6 placement tool without hardware."""
import unittest

import numpy as np

from placement_motion import MAX_SEARCH, SEARCH_SPEED, placement_profile, seating_step


class PlacementMotionTests(unittest.TestCase):
    def trajectory(self, distance, stretch=1):
        period = .05
        duration, progress = placement_profile(distance, .08, .01, period)
        count = stretch * max(20, int(np.ceil(duration / period)))
        positions = distance * progress(np.arange(count + 1) / count)
        self.assertAlmostEqual(positions[0], 0.)
        self.assertAlmostEqual(positions[-1], distance)
        velocity = np.diff(positions) / period
        self.assertGreater(velocity.min(), 0.)
        self.assertLessEqual(velocity.max(), .08 + 1e-10)
        left = distance - positions[1:]
        self.assertLessEqual(velocity[left <= .020].max(), .01 + 1e-10)
        start = seating_step(distance, .08, .01, period, count) - 1
        self.assertLessEqual(velocity[start:].max(), .01 + 1e-10)
        if start:
            self.assertGreater(left[start-1], .020 - 1e-10)
            self.assertLessEqual(left[start], .020 + 1e-10)
        return velocity, left

    def test_approach_blends_without_pause(self):
        velocity, left = self.trajectory(.1)
        self.assertGreater(velocity.max(), .075)
        self.assertLess(len(velocity)*.05, 5.)
        self.assertGreater(velocity[(left < .060) & (left > .005)].min(), .009)
        self.assertLess(velocity[-1], .001)

    def test_short_descent_stays_slow(self):
        for mm in (1, 8, 10, 11, 19, 20, 21, 25):
            velocity, _ = self.trajectory(mm/1000)
            self.assertLessEqual(velocity.max(), .01 + 1e-10)
            self.assertEqual(seating_step(mm/1000, .08, .01, .05, len(velocity)), 1)

    def test_same_speed_and_retimed_descent(self):
        self.assertEqual(seating_step(.027, .01, .01, .05, 74), 1)
        self.assertEqual(seating_step(.100, .08, .01, .05, 1000), 1)
        self.assertGreater(seating_step(.100, .08, .01, .05, 100), 1)

    def test_boundary_steps_and_joint_retiming(self):
        for mm in np.linspace(25, 300, 201):
            for stretch in (1, 2):
                self.trajectory(mm/1000, stretch)

    def test_search_slows_before_nominal_seat_even_after_retiming(self):
        for nominal in (.0004,.002,.0031,.006,.01,.012,.020,.026,.03,.08033835,.24):
            for search in (.0001,.001,.0025,MAX_SEARCH,.0143):
                distance = nominal + search
                duration, progress = placement_profile(distance,.08,.01,.05,search)
                for stretch in (1,2):
                    n = stretch * max(20, int(np.ceil(duration/.05)))
                    travel = distance * progress(np.arange(n+1)/n)
                    speed = np.diff(travel)/.05
                    self.assertAlmostEqual(travel[-1], distance)
                    self.assertGreater(speed.min(), 0.)
                    self.assertLessEqual(speed.max(), .08000001)
                    first = seating_step(distance,.08,.01,.05,n,search) - 1
                    self.assertLessEqual(travel[first], max(0.,nominal-.020)+1e-10)
                    self.assertLessEqual(speed[first:].max(), .01000001)
                    self.assertLessEqual(speed[travel[1:]>=nominal].max(), SEARCH_SPEED+1e-10)

    def test_start_inside_probe_window_stays_at_probe_speed(self):
        duration, progress = placement_profile(.0143,.08,.01,.05,.0143)
        n = int(np.ceil(duration/.05))
        travel = .0143 * progress(np.arange(n+1)/n)
        self.assertAlmostEqual(travel[-1],.0143)
        self.assertLessEqual(np.diff(travel).max()/.05,SEARCH_SPEED)
        self.assertEqual(seating_step(.0143,.08,.01,.05,n,.0143),1)

    def test_invalid_search_cannot_extend_a_plan(self):
        for search in (-.001, float("nan"), .1001, float("inf")):
            with self.assertRaises(ValueError):
                placement_profile(.1,.08,.01,.05,search)
