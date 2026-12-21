"""Local RGB history for reviewing ACT grip faults after the camera workers exit."""
from collections import deque
import csv
import json


class History:
    def __init__(self, job):
        self.fault = job / "move/fault.json"
        self.frames = deque(maxlen=36)
        self.remaining = None

    def observe(self, seq, exposure, rgb):
        # eyes.py already owns a new RGB array for each frame. Keep references only.
        if self.remaining == 0:
            return
        self.frames.append((seq, exposure, rgb))
        if self.remaining is not None:
            self.remaining -= 1
        else:
            try:
                if self.fault.is_file():
                    self.remaining = 5
            except OSError:
                # History must never cause a camera fault.
                return


def save_review(job, histories):
    fault = job / "move/fault.json"
    if not fault.is_file():
        return
    event = json.loads(fault.read_text())
    row = event["row"]
    if row["gripper"]["0x0201"] != 3 and event["error"] not in (
            "lost grasp without release", "unexpected gripper contact"):
        return
    from PIL import Image

    zero = row.get("tool_end", row["received"])
    out = job / "grip_review"
    out.mkdir()
    with (out / "frames.csv").open("x", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("camera", "frame", "exposure", "relative_ms", "file"))
        for camera, history in histories.items():
            for seq, exposure, rgb in history.frames:
                dt = exposure - zero
                if -2.5 <= dt <= .5:
                    name = f"{camera}_{seq}.png"
                    Image.fromarray(rgb).save(out / name, compress_level=1)
                    writer.writerow((camera, seq, exposure, round(1000 * dt, 2), name))

    # The fault row precedes target selection and is absent from the command trace.
    rows = [json.loads(line) for line in (job / "move/trace.jsonl").read_text().splitlines()]
    with (out / "timeline.csv").open("x", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("feedback_ms", "state", "position_reg", "target_echo_reg",
                         "act_predicted_reg", "jaw_write_reg", "jaw_sent_ms", "fault"))
        for r in [*rows, row]:
            dt = r.get("tool_end", r["received"]) - zero
            if dt < -2.5:
                continue
            jaw = r.get("kind") == "jaw"
            g = r["gripper"]
            writer.writerow((round(1000 * dt, 2), g["0x0201"], g["0x0202"], r["jaw_command"],
                             r.get("predicted_reg"), r["reg"] if jaw else None,
                             round(1000 * (r["sent"] - zero), 2) if jaw else None,
                             event["error"] if r is row else None))
