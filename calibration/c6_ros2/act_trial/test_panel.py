"""Offscreen operator controls. Never spawn run.py or use a real job folder."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import panel


class PanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = panel.QApplication.instance() or panel.QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory(dir=panel.CHECK)
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        context = patch.multiple(panel, CHECK=base, LAST=base/"last")
        context.start()
        self.addCleanup(context.stop)
        self.path = base/"act40.mock"
        self.path.mkdir()
        self.w = panel.Panel(monitor=False)
        self.addCleanup(self.w.deleteLater)
        self.proc = patch.object(self.w.launch, "start")
        self.spawn = self.proc.start()
        self.addCleanup(self.proc.stop)

    def test_idle_then_single_click(self):
        self.w.render(None, False)
        self.spawn.assert_not_called()
        self.assertFalse(self.w.stop.isEnabled())
        self.w.start.click()
        self.w.start.click()
        self.spawn.assert_called_once_with("/usr/bin/python3",["-B",str(panel.SRC/"run.py"),"move"])

    def test_profile_and_check(self):
        self.w.render(None,False)
        self.w.check.click()
        self.assertEqual(self.spawn.call_args.args[1],["-B", str(panel.SRC/"run.py"), "check"])
        self.w.render(None,False)
        self.w.start.click()
        self.assertEqual(self.spawn.call_args.args[1],["-B", str(panel.SRC/"run.py"), "move"])

    def test_park_is_independent(self):
        self.w.render(None, False)
        self.assertEqual(self.w.bar.maximum(), panel.LIMIT)
        self.assertFalse(hasattr(self.w, "details"))
        self.w.park.click()
        self.w.park.click()
        self.spawn.assert_called_once_with("/usr/bin/python3", ["-B",str(panel.SRC/"run.py"),"park"])
        (self.path/"request.json").write_text(json.dumps(dict(mode="park")))
        (self.path/"session.jsonl").write_text(json.dumps(dict(event="started", name="physics")))
        self.w.render(self.path, True)
        self.assertIn("Isaac Sim", self.w.status.text())
        self.assertEqual(self.w.bar.maximum(), 240)
        self.assertFalse(self.w.park.isEnabled())
        self.assertFalse(self.w.start.isEnabled())
        self.assertTrue(self.w.stop.isEnabled())
        (self.path/"result.json").write_text(json.dumps(dict(outcome="parked")))
        self.w.render(self.path, False)
        self.assertTrue(self.w.start.isEnabled())
        self.assertIn("等待手动", self.w.status.text())
        self.assertTrue(self.w.start.isEnabled())
        self.assertEqual(self.spawn.call_count, 1)

    def test_limit_is_session_specific(self):
        (self.path/"move").mkdir()
        (self.path/"status").mkdir()
        (self.path/"status/state.json").write_text("[{}]")
        (self.path/"result.json").write_text(json.dumps(dict(outcome="sequence_complete")))
        for end, reason, limit in [(840,"limit",None),(845,"learned",1000),(1000,"limit",1000)]:
            request = dict(mode="move",continuous=True)
            if limit:
                request = dict(mode='move', profile=panel.PROFILE, step_limit=limit)
            (self.path/"request.json").write_text(json.dumps(request))
            row = dict(progress=end, gripper={"0x0201":1}, width_mm=145.,
                       tip_mm=[1.,2.,920.], end_reason=reason)
            (self.path/"move/trace.jsonl").write_text(json.dumps(row))
            self.w.render(self.path, False)
            self.assertEqual(self.w.values[0].text(), f"{end} / {limit or 840}")
            self.assertEqual(self.w.bar.maximum(), limit or 840)
            self.assertIn(f"{end} 步", self.w.status.text())
            self.assertEqual("终止头" in self.w.status.text(), reason == "learned")

    def test_stop_and_history(self):
        job = self.path
        (job/"request.json").write_text(json.dumps(dict(mode="move",profile=panel.PROFILE,step_limit=1000)))
        (job/"move").mkdir()
        row = dict(progress=224,gripper={"0x0201":2},width_mm=60.7,tip_mm=[1,2,858.])
        (job/"move/trace.jsonl").write_text(json.dumps(row)+"\n{")
        self.w.render(job,True)
        self.assertEqual(self.w.values[3].text(),"夹持")
        self.assertEqual(self.w.bar.value(),224)
        self.assertFalse(self.w.start.isEnabled())
        self.assertFalse(self.w.check.isEnabled())
        self.assertFalse(hasattr(self.w, "mode"))
        self.w.stop.click()
        self.assertTrue((job/"stop.request").exists())
        self.spawn.assert_not_called()
        (job/"result.json").write_text(json.dumps(dict(outcome="stopped")))
        self.w.render(job,False)
        self.assertFalse(self.w.stop.isEnabled())
        self.assertTrue(self.w.start.isEnabled())

    def test_wrong_session(self):
        (self.path/"owner.json").write_text(json.dumps(dict(invocation="old")))
        panel.LAST.write_text(str(self.path))
        raw = b"ActiveState=active\nInvocationID=new\n"
        with patch.object(self.w.monitor,"readAllStandardOutput",return_value=raw):
            self.w.refresh(0)
        self.assertFalse(self.w.stop.isEnabled())
        self.assertFalse(self.w.start.isEnabled())
        self.w.stop.click()
        self.assertFalse((self.path/"stop.request").exists())

    def test_failed_park_read(self):
        (self.path/"request.json").write_text('{"mode":"park"}')
        (self.path/"result.json").write_text(json.dumps(
            dict(outcome="error", error="Command [park-read] returned non-zero exit status 1")))
        (self.path/"read.log").write_text("bwrap: setting up uid map: Permission denied")
        self.w.render(self.path, False)
        self.assertIn("未发出动作",self.w.status.text())
        self.assertIn("隔离环境",self.w.status.text())
        self.spawn.assert_not_called()

    def test_hide_and_wake_never_dispatch(self):
        self.w.resident = True
        self.w.render(None, False)
        self.w.show()
        self.w.close()
        self.assertFalse(self.w.isVisible())
        with patch.object(self.w, "poll"):
            self.w.present()
        self.assertTrue(self.w.isVisible())
        self.assertFalse(self.w.start.isEnabled())
        self.w.timer.stop()
        self.spawn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
