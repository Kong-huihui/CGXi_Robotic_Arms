"""Force reader regression tests. No robot connection or movement."""
import json
import socket
import time
import unittest
from unittest.mock import patch

from force_watch import ForceWatch, contact_observation


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.contact = dict(status="pending", threshold=2.5, baseline=dict(raw=[0.] * 6))
        def start(*args, pass_fds, **kwargs):
            self.writer = socket.fromfd(pass_fds[0], socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with patch("force_watch.subprocess.Popen", side_effect=start):
            self.watch = ForceWatch(self.contact)
        self.addCleanup(self.writer.close)
        self.addCleanup(self.watch.channel.close)
        self.row = {}

    def send(self, force, torque=0.):
        s = dict(available=True, time=time.monotonic(), raw=[0, 0, force, 0, 0, torque])
        self.writer.send(json.dumps(s).encode())
        return s

    def test_crossing_followed_by_rebound_stays_latched(self):
        self.send(0.1)
        crossing = self.send(-2.5)
        self.send(0.)
        self.assertTrue(self.watch.wait(self.row))
        self.assertTrue(self.watch.wait(self.row))
        self.assertEqual(self.contact["sample"], crossing)
        self.assertEqual(self.contact["status"], "contact_detected")
        self.assertEqual(len(self.row["wrench_samples"]), 2)

    def test_samples_preserved_and_torque_does_not_trip(self):
        frames = [self.send(i / 10, 10) for i in range(5)]
        self.assertFalse(self.watch.wait(self.row))
        self.assertEqual(self.row["wrench_samples"], frames)
        self.assertEqual(self.contact["peak_force_change_norm"], .4)
        self.assertEqual(self.contact["status"], "pending")

    def test_do_not_reuse_old_sample(self):
        self.send(.1)
        now = time.monotonic()
        self.assertTrue(self.watch.wait(self.row, after=now, deadline=now))
        self.assertEqual(self.contact["status"], "feedback_unavailable")

    def test_disconnect(self):
        self.writer.close()
        self.assertTrue(self.watch.wait(self.row))
        self.assertEqual(self.contact["status"], "feedback_unavailable")

    def test_invalid_measurement(self):
        self.writer.send(b'{"available":false,"rc":7}')
        self.assertTrue(self.watch.wait(self.row))
        self.assertEqual(self.contact["sample"]["rc"], 7)

    def test_reference_and_vector_norm(self):
        self.contact["baseline"]["raw"] = [5., 1., 0., 0., 0., 0.]
        self.assertTrue(contact_observation(self.contact, dict(available=True, raw=[7,2.5,0,0,0,0])))
        self.assertEqual(self.contact["force_change_norm"], 2.5)

    def test_contact_during_approach_or_transition_halts_without_seating(self):
        for end in (1., 2.005):
            with self.subTest(end=end):
                c = dict(self.contact,seat_step=40,seat_started=2.)
                s = dict(time=end,read_seconds=.01,raw=[0,0,-34.89,0,0,0],available=True)
                self.assertTrue(contact_observation(c,s))
                self.assertEqual(c["status"],"early_contact")
                self.assertEqual(c["approach_peak"],34.89)
                self.assertNotIn("seat_samples",c)

    def test_below_threshold_approach_then_seating_contact(self):
        c = self.contact
        c["seat_step"] = 40

        def feed(t, f):
            s = dict(time=t, read_seconds=.01, raw=[0, 0, f, 0, 0, 0], available=True)
            return contact_observation(c, s)

        self.assertFalse(feed(1., 2.066))
        c["seat_started"] = 2.
        self.assertFalse(feed(2.005, 1.696))
        self.assertEqual(c["sample"]["time"], 2.005)
        self.assertEqual(c["approach_peak"], 2.066)
        self.assertNotIn("seat_samples", c)
        self.assertFalse(feed(2.020, .1))
        self.assertTrue(feed(2.030, -2.506))
        self.assertEqual(c["seat_samples"], 2)
        self.assertEqual(c["peak_force_change_norm"], 2.506)
        self.assertEqual(c["status"], "contact_detected")

    def test_failed_read_during_approach_still_interrupts(self):
        self.contact["seat_step"] = 40
        self.writer.close()
        self.assertTrue(self.watch.wait(self.row))
        self.assertEqual(self.contact["status"], "feedback_unavailable")
