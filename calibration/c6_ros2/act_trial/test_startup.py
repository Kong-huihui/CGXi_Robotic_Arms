"""Check ACT dispatch order with stub processes only. No SDK, cameras or GPU."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from temporal import PROFILE, LIMIT

import worker


class StartupTest(unittest.TestCase):
    def exercise(self, mode, invalid=False, bad_preview=False):
        with TemporaryDirectory(dir=worker.CHECK) as tmp:
            job = Path(tmp)
            (job/"request.json").write_text(json.dumps(dict(mode=mode, profile=PROFILE, step_limit=LIMIT)))
            model = job/"pretrained_model"
            model.mkdir()
            for name in ("config.json", "model.safetensors"):
                (model/name).touch()
            record = dict(arm="Right", q_deg=worker.PARK,
                          gripper=[{"0x0202": 995, "0x0201":1, "0x0200":1}])
            cabinet = dict(queue=int(invalid), moving=0, mode=103)
            check = job/"check"
            started = []

            def fake_start(argv, *, stdout, **kwargs):
                name = Path(stdout.name).stem
                started.append(name)
                if name == "policy":
                    self.assertEqual(argv[-1], "--preload")
                    self.assertFalse((job/"snapshot.json").exists())
                if name in ("check","move"):
                    self.assertFalse((job/"launch.verified").exists())
                    check.mkdir()
                    (check/"snapshot.json").write_text(json.dumps([record,cabinet]))
                    (check/"measurement.json").write_text(json.dumps(dict(writes_enabled=False,
                        feedback_frames=8, motion_requests=0, gripper_writes=0)))
                    if not invalid:
                        (job/"ipc/ready").touch()
                        (job/"preview.json").touch()
                        (check/"queries.jsonl").touch()
                        (check/"feedback.jsonl").touch()
                        (check/"passed.json").write_text(json.dumps(dict(window=40,
                            frames=8 if bad_preview else 9)))
                if name == "move":
                    manifest = (job/"verified").read_text()
                    self.assertNotIn("mock.log", manifest)
                    self.assertNotIn("test.log", manifest)
                    self.assertIn("end109.safetensors", manifest)
                    self.assertIn("temporal.py", manifest)
                if name == "status":
                    self.assertTrue((job/"ipc/snapshot.ready").is_file())
                    self.assertIn("check/queries.jsonl", (job/"launch.verified").read_text())
                return Mock(pid=100+len(started), **{"wait.return_value":0,"poll.return_value":None})

            old_mask = os.umask(0o077)
            self.addCleanup(os.umask, old_mask)
            with patch.object(worker, "MODEL", job), patch.object(worker, "signal"), \
                 patch.object(worker, "subprocess") as procs, \
                 patch.object(sys, "path", sys.path.copy()), patch.object(sys, "argv", ["worker",mode]), \
                 patch.dict(sys.modules, sigrec=Mock(records=Mock(return_value=[]))):
                procs.Popen.side_effect = fake_start
                procs.run.side_effect = lambda *a, **kw: (job/"signal_info.so").touch()
                if invalid:
                    with self.assertRaisesRegex(RuntimeError, "training start"):
                        worker.session(job, "test")
                    self.assertFalse((job/"ipc/snapshot.ready").exists())
                elif bad_preview:
                    with self.assertRaisesRegex(RuntimeError, "incomplete ACT preview"):
                        worker.session(job, "test")
                else:
                    worker.session(job, "test")
            self.assertEqual((job/"launch.verified").exists(), mode=="move" and not (invalid or bad_preview))
            self.assertTrue((job/"ipc/quit").exists())
            return started

    def test_live_dispatch(self):
        for mode in ("check", "move"):
            with self.subTest(mode=mode):
                calls = ["eyes","policy",mode]
                if mode == "move":
                    calls.append("status")
                self.assertEqual(self.exercise(mode), calls)

    def test_bad_snapshot_never_published(self):
        self.assertEqual(self.exercise("move", invalid=True), ["eyes","policy","move"])

    def test_missing_steady_frame_never_releases(self):
        self.assertEqual(self.exercise("move", bad_preview=True), ["eyes","policy","move"])


if __name__ == "__main__":
    unittest.main()
