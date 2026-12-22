"""Offscreen Qt tests. Use a private stub for all live modes, never a real device."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

import panel_runtime as runtime
from pico_panel import Panel, SettingsPage
from pico_settings import Settings
from panel_tracking import delay_ms, latest_grip

STUB = r"""
set -eu
base="$(dirname "$0")"
if [[ $1 == listen ]]; then
    out="$(mktemp -d "$base/listen.XXXXXXXX")"
    echo PICO_C6_RECEIVER="$out"
    trap 'exit 0' TERM
    sleep .15
    touch "$out/receiver.ready"
    while true; do sleep .04; done
fi
[[ "$PICO_C6_RECEIVER" == "$base/listen."* && -f "$PICO_C6_RECEIVER/receiver.ready" ]]
out="$(mktemp -d "$PICO_C6_RECEIVER/reset-XXXX")"
echo PICO_C6_OUTPUT "$out"
echo "$@" > "$out/args"
echo WAIT_PICO
if [[ -f "$base/fault" ]]; then
    echo 'PICO_C6_BLOCKED injected error'
    exit 1
fi
while [[ ! -f "$out/stop.request" ]]; do sleep .04; done
echo PICO_PANEL_STOPPED
"""


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=runtime.ROOT/".isaacsim-local")
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name).resolve()
        (self.path/"pico.sh").write_text(STUB)
        patcher = patch.multiple(runtime, HERE=self.path, DATA=self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.panel = Panel()
        self.rt = self.panel.rt
        self.panel.show()
        self.addCleanup(self.close)

    def wait(self, predicate, seconds=4):
        end = time.monotonic()+seconds
        while not predicate() and time.monotonic()<end:
            QTest.qWait(25)
        self.assertTrue(predicate(), self.panel.log.toPlainText())

    def close(self):
        self.panel.close()
        self.wait(lambda: not self.panel.isVisible())
        self.rt.timer.stop()
        self.panel.deleteLater()

    def test_idle_follow_stop_shadow_and_close(self):
        self.assertFalse(self.rt.mode or self.rt.service.state())
        self.panel.go.click()
        self.assertFalse(self.panel.go.isEnabled())
        self.wait(lambda: self.rt.stage == "等待手柄")
        out = self.rt.folder
        self.assertEqual((out/"args").read_text().split(), ["follow","--grasp",*Settings().arguments(),"--rmpflow"])
        self.panel.stop.click()
        self.wait(lambda: not self.rt.mode)
        self.assertTrue((out/"stop.request").exists() and self.rt.ready)
        self.panel.grasp.setChecked(False)
        self.panel.shadow.click()
        self.wait(lambda: self.rt.stage == "等待手柄")
        self.assertNotEqual(out,self.rt.folder)
        self.assertEqual((self.rt.folder/"args").read_text().split(), ["shadow",*Settings().arguments(),"--rmpflow"])
        self.panel.close()
        self.wait(lambda: not self.panel.isVisible())
        self.assertFalse(self.rt.job.state() or self.rt.service.state())

    def test_cancel_during_startup(self):
        self.panel.go.click()
        self.panel.stop.click()
        self.wait(lambda: self.rt.ready)
        self.assertFalse(self.rt.job.state() or self.rt.mode or self.rt.folder)

    def test_service_restart_uses_new_receiver(self):
        self.panel.service.click()
        self.wait(lambda: self.rt.ready)
        first = self.rt.receiver
        self.panel.service.click()
        self.wait(lambda: not self.rt.service_stopping)
        self.panel.go.click()
        self.wait(lambda: self.rt.stage == "等待手柄")
        self.assertNotEqual(first, self.rt.folder.parent)
        self.assertEqual(self.rt.receiver, self.rt.folder.parent)

    def test_edit_save_and_reload(self):
        self.panel.planner.setCurrentIndex(1)
        page = SettingsPage(self.panel)
        settings = Settings(35, 10, 25, True, -9.19, 8.99)
        page.load(settings)
        self.assertIn("35 mm", page.examples["translation"].text())
        self.assertIn("40.0 ms", page.examples["hz"].text())
        page.save.click()
        self.assertEqual(Settings.load(self.rt.settings_file), settings)
        self.assertEqual(self.panel.parameters[0].text(), "35 %")
        self.assertEqual(self.panel.parameters[-1].text(), "伸手标定")
        self.panel.go.click()
        self.assertFalse(self.panel.edit.isEnabled())
        self.wait(lambda: self.rt.stage == "等待手柄")
        self.assertEqual((self.rt.folder/"args").read_text().split(),
                         ["follow", "--grasp", *settings.arguments()])
        with self.assertRaises(RuntimeError):
            self.rt.save_settings(Settings())

    def test_legacy_config_and_disable_without_erasing_axes(self):
        self.rt.settings_file.write_text('{"translation":45,"rotation":8,"hz":15}')
        self.assertEqual(Settings.load(self.rt.settings_file), Settings(45, 8, 15))
        page = SettingsPage(self.panel)
        page.load(Settings(45, 8, 15, True, -9.19, 8.99))
        page.aligned.click()
        self.assertFalse(page.forward.isEnabled())
        page.save.click()
        settings = Settings.load(self.rt.settings_file)
        self.assertEqual(settings, Settings(45, 8, 15, False, -9.19, 8.99))
        self.assertEqual(settings.arguments(), Settings(45, 8, 15).arguments())

    def test_edit_cancel_and_defaults(self):
        initial = Settings(40, 3, 19)
        self.rt.save_settings(initial)
        page = SettingsPage(self.panel)
        self.assertEqual(page.fields["hz"].value(), 19)
        page.defaults.click()
        self.assertEqual(page.fields["hz"].value(), 20)
        page.reject()
        self.assertEqual(self.rt.settings, initial)
        self.assertEqual(Settings.load(self.rt.settings_file), initial)

    def test_invalid_values(self):
        for axes in [(90, 0), (0, 180), (float("nan"), 0), (181, 181), (False, 0)]:
            with self.assertRaises(ValueError):
                Settings(50, 5, 20, True, *axes)
        for args in [(5, 0, 0), (50, 5, 31), (-1, 1, 1), (101, 1, 1), (0, 101, 20), (0, True, 20)]:
            with self.assertRaises(ValueError):
                Settings(*args)

    def test_cancel_before_output_path(self):
        self.panel.service.click()
        self.wait(lambda: self.rt.ready)
        self.panel.go.click()
        self.panel.stop.click()
        self.wait(lambda: not self.rt.mode)
        self.assertTrue((self.rt.folder/"stop.request").exists())

    def test_failure_not_retried(self):
        (self.path/"fault").touch()
        self.panel.go.click()
        self.wait(lambda: self.rt.problem and not self.rt.mode)
        self.assertIn("injected error", self.rt.problem)
        self.assertTrue(self.panel.go.isEnabled())
        self.assertEqual(len(list(self.path.glob("listen.*/reset-*"))),1)

    def test_incomplete_trace_and_rate(self):
        p = self.path/"trace.jsonl"
        row = dict(kind="arm", mode="FOLLOW", arm_sent=1., started=.99)
        raw = json.dumps(row)
        p.write_text(raw[:-1])
        t = runtime.Trace()
        self.assertFalse(list(t.read(p)))
        with p.open("a") as f:
            f.write(raw[-1]+"\n"+json.dumps(dict(row,arm_sent=1.05,started=1.04))+"\n")
        self.assertEqual(len(list(t.read(p))), 2)
        self.assertAlmostEqual(t.hz(),20.)
        self.assertFalse(list(t.read(p)))

    def test_fixed_rate_and_sim_launch(self):
        self.rt.save_settings(Settings(73, 48, 23))
        self.panel.go.click()
        self.wait(lambda: self.rt.stage == "等待手柄")
        self.assertEqual((self.rt.folder/"args").read_text().split(),
                         ["follow","--grasp", *Settings(73,48,20).arguments(), "--rmpflow"])
        self.panel.stop.click()
        self.wait(lambda: not self.rt.mode)
        self.panel.sim.click()
        self.wait(lambda: self.rt.folder and (self.rt.folder/"args").exists())
        self.assertEqual((self.rt.folder/"args").read_text().strip(), "sim")
        self.assertFalse(self.panel.go.isEnabled())
        self.assertFalse(self.panel.planner.isEnabled())

    def test_delay_and_grip_boundaries(self):
        def point(i):
            return dict(grip_id=3, target_mm=[i,0,0],actual_mm=[i-4,0,0],
                        target_deg=[0,1,0],actual_deg=[0,1,0])
        rows=[dict(started=i*.05,tracking=point(i)) for i in range(100)]
        self.assertEqual(delay_ms(latest_grip(rows),"mm"),200)
        self.assertIsNone(delay_ms(latest_grip(rows),"deg"))
        rows[-1]["tracking"]["grip_id"]=4
        self.assertEqual(len(latest_grip(rows)),1)
        self.assertIsNone(delay_ms(latest_grip(rows),"mm"))

    def test_review_no_process_and_scrubbing(self):
        path = self.path/"log.jsonl"
        row = dict(physics_step=12,tick=1,feedback=[dict(gap_mm=72.)],
                   pico=dict(modes=["FOLLOW"],frame=[0,0,True,1.,.5,[]],
                             tracking=dict(grip_id=10,distance_mm=3.,error_deg=5.,
                                           raw_mm=[1,2,3],target_mm=[1,2,3],actual_mm=[1,2,0],
                                           raw_deg=[5,0,0],target_deg=[5,0,0],actual_deg=[0,0,0])))
        path.write_text(json.dumps(row)+"\n"+json.dumps(dict(row,physics_step=24,tick=2))+"\n")
        self.panel.load_record(path)
        self.panel.scrub.setValue(0)
        self.assertEqual(self.panel.state.text(),"历史回看")
        self.assertEqual(self.panel.metrics[1].text(),"5.0")
        self.panel.plots[0][1].setCurrentIndex(3)
        self.assertEqual(self.panel.plots[0][2][2].text(),"0.0")
        self.panel.leave_review()
        self.assertFalse(self.rt.job.state() or self.rt.service.state() or self.rt.mode)


if __name__ == "__main__":
    unittest.main()
