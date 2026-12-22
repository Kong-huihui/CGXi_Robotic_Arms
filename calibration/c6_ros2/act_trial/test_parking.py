"""Dispatch and readback tests. All device and simulator calls are fakes."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from run import CHECK
from parking import PARK, park


class ReturnTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=CHECK)
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name)
        (self.job/"request.json").write_text('{"mode":"park"}')
        self.calls = []
        self.eyes = Mock()
        self.eyes.poll.return_value = None
        for cam in ("beam", "right_wrist"):
            (self.job/(cam+".png")).touch()
        self.q = [63., -45., 128., 278., 51., 266.]
        self.initial = {}
        self.final = {}
        self.cancel = False

    def state(self, folder, q, jaw, state=1, tip=(411., -339., 927.), queue=0):
        grip = {"0x0200":1, "0x0201":state, "0x0202":jaw}
        record = dict(arm="Right", q_deg=q, gripper=[grip,grip])
        row = dict(q_deg=q, mode=103, moving=0, path_status=0, gripper=grip, jaw_command=jaw)
        cabinet = dict(mode=103, moving=0, queue=queue)
        (self.job/folder).mkdir()
        (self.job/folder/"state.json").write_text(json.dumps([record,cabinet,row,tip]))

    def fake_run(self, name, argv):
        self.calls.append(name)
        self.assertEqual(argv[-1], "status" if name=="status" else "park-"+name)
        if name == "read":
            self.state("park-read", **dict({"q":self.q, "jaw":965}, **self.initial))
        if name == "ready":
            self.state("park-ready", self.q, 995)
        if name == "move" and self.cancel:
            (self.job/"stop.request").touch()
        if name == "status":
            self.state("status", **dict({"q":PARK, "jaw":995}, **self.final))

    def dispatch(self):
        with patch("parking.simulate",side_effect=lambda *_: self.calls.append("sim")), \
             patch("parking.seal",side_effect=lambda *_: self.calls.append("seal")):
            return park(self.job, self.fake_run, None, self.eyes)

    def test_return(self):
        self.assertEqual(self.dispatch(),"parked")
        self.assertEqual(self.calls,["read","open","ready","sim","test","mock","check","seal","move","status"])

    def test_open_is_skipped(self):
        self.initial.update(jaw=995)
        self.assertEqual(self.dispatch(),"parked")
        self.assertNotIn("open",self.calls)

    def test_home(self):
        self.initial.update(q=PARK,jaw=995)
        self.assertEqual(self.dispatch(),"already_parked")
        self.assertEqual(self.calls,["read"])

    def test_wrong_start(self):
        for args in (dict(state=2),dict(state=3),dict(queue=1),dict(tip=[-30.,-338.,920.])):
            with self.subTest(args=args), TemporaryDirectory(dir=CHECK) as name:
                self.job = Path(name)
                (self.job/"request.json").write_text('{"mode":"park"}')
                self.initial = args
                self.calls.clear()
                with self.assertRaises(RuntimeError):
                    self.dispatch()
                self.assertEqual(self.calls,["read"])

    def test_no_success_on_bad_readback(self):
        self.final.update(q=self.q)
        with self.assertRaisesRegex(RuntimeError,"未到达"):
            self.dispatch()
        self.assertEqual(self.calls[-1],"status")

    def test_stop(self):
        self.cancel = True
        self.assertEqual(self.dispatch(),"stopped")
        self.assertEqual(self.calls[-1],"status")

    def test_cannot_replay_into_live(self):
        with self.assertRaisesRegex(RuntimeError,"mode"):
            park(self.job, self.fake_run, self.job, self.eyes)
        self.assertFalse(self.calls)


if __name__ == "__main__":
    unittest.main()
