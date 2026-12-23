"""Offline tests of the local camera history. No camera or cabinet imports."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import numpy as np

from grip_review import History, save_review


class ReviewTest(unittest.TestCase):
    def test_history_and_commands(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
            job = Path(tmp)
            move = job / "move"
            move.mkdir()
            histories = {k: History(job) for k in ("beam", "right_wrist")}
            rgb = np.zeros((4, 8, 3), dtype=np.uint8)
            for n in range(100):
                for h in histories.values():
                    h.observe(n, n / 10, rgb)
            save_review(job, histories)
            self.assertFalse((job / "grip_review").exists())

            def sample(t, state, **fields):
                return dict(received=t + .01, tool_end=t, jaw_command=356,
                            gripper={"0x0201": state, "0x0202": 356}, **fields)
            rows = [sample(7, 2), sample(9.9, 2, predicted_reg=359, kind="arm", reg=356),
                    sample(9.95, 2, predicted_reg=365, kind="jaw", reg=365, sent=9.97)]
            (move / "trace.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))
            fault = {"error": "gripper object dropped", "row": sample(10, 3)}
            (move / "fault.json").write_text(json.dumps(fault))
            for n in range(100, 200):
                for h in histories.values():
                    h.observe(n, n / 10, rgb)
            save_review(job, histories)
            out = job / "grip_review"
            with (out / "frames.csv").open() as f:
                frames = list(csv.DictReader(f))
            for key in histories:
                self.assertEqual([int(r["frame"]) for r in frames if r["camera"] == key],
                                 list(range(75, 106)))
            self.assertTrue(all((out / r["file"]).is_file() for r in frames))
            with (out / "timeline.csv").open() as f:
                log = list(csv.DictReader(f))
            self.assertEqual([r["jaw_write_reg"] for r in log], ["", "365", ""])
            self.assertEqual(log[0]["act_predicted_reg"], "359")
            self.assertEqual(float(log[1]["jaw_sent_ms"]), -30)
            self.assertEqual(float(log[2]["feedback_ms"]), 0)
            self.assertEqual(log[2]["fault"], fault["error"])

    def test_event_filter(self):
        for reason, expected in [("lost grasp without release", True),
                                 ("unexpected gripper contact", True),
                                 ("cabinet jaw target changed", False)]:
            with self.subTest(reason=reason), TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
                job = Path(tmp)
                (job / "move").mkdir()
                (job / "move/trace.jsonl").touch()
                row = dict(received=1, jaw_command=356, gripper={"0x0201": 1, "0x0202": 356})
                (job / "move/fault.json").write_text(json.dumps(dict(row=row, error=reason)))
                save_review(job, {})
                self.assertEqual((job / "grip_review").exists(), expected)


if __name__ == "__main__":
    unittest.main()
