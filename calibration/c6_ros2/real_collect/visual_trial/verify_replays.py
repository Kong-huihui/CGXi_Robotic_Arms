#!/usr/bin/python3 -B
"""Compare three saved starts to their original nominal plans. No live modes."""
import argparse
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from PIL import Image

from prepare import CHECK, PYTHON, SRC, read, write
from tracker import Tracker

CASES = [("direct.xKhTpk2t", "up-left", -9),
         ("live_start.uYUqjT9w", "up-right", -8),
         ("vision.BPyOlMrM", "up-right-low", -14)]


def replay(source, profile, angle, full, online):
    cmd = [PYTHON, "-B", SRC / "prepare.py", "replay", source, "--profile", profile,
           "--edge-deg", str(angle)]
    if full:
        cmd.append("--regression")
    if online:
        cmd.append("--online")
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(result.stdout, end="", flush=True)
    result.check_returncode()
    job = Path(next(s[4:] for s in result.stdout.splitlines() if s.startswith("JOB ")))
    if any((job / n).exists() for n in ("move", "check", "token", "verified", "live-scan.json")):
        raise AssertionError("unexpected live artifacts")
    old = read(source / "plan/direct.json")
    new = read(job / "plan/direct.json")
    if online:
        if not new.get("online") or "points" in new or len(new["anchors"]) != 13:
            raise AssertionError("unexpected precomputed path")
    elif len(new["points"]) != 1028 or new["points"] != old["points"]:
        raise AssertionError("joint, TCP, jaw, phase or timing mismatch")
    # Captured after mock execution. The planner never sees the old joint targets.
    actual = np.load(job / "mock/dispatch.npy", allow_pickle=False)
    expected = np.array([p["joints_deg"] for p in old["points"]])
    np.testing.assert_allclose(actual, expected, atol=.015, rtol=0.)
    delta = float(np.max(np.abs(actual-expected)))
    execution = read(job / "mock/result.json")
    for key in ["pick_mm", "drop_mm", "initial_q_deg", "control_hz"]:
        if new[key] != old[key]:
            raise AssertionError(key)
    # Synthetic translation of the saved beam frame exercises the new dynamic windows.
    img = np.asarray(Image.open(source / "beam_site.png"))
    tracker = Tracker(img)
    for dx, dy in [(0, 0), (3, -2), (-2, 1)]:
        measured = tracker.track(np.roll(img, (dy, dx), axis=(0, 1)))
        np.testing.assert_allclose(measured[:, :2], [[dx, dy]] * 6, atol=.12)
        if not np.all(measured[:, 2] > .90):
            raise AssertionError("registration")
    report = read(job / "preparation.json")
    return dict(source=source.name, profile=profile, edge_deg=angle, folder=job.name,
                online=online, max_joint_difference_deg=delta,
                matched_points=len(actual), timing_s=report["timing_s"],
                solve=execution["solve"], tick=execution["tick"],
                build=report["build"], registration="three known shifts matched")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--regression", action="store_true")
    parser.add_argument("--online", action="store_true")
    params = parser.parse_args()
    results = [replay(CHECK / name, profile, angle, params.regression, params.online)
               for name, profile, angle in CASES]
    folder = Path(tempfile.mkdtemp(dir=CHECK, prefix="trial-report."))
    write(folder / "results.json", results)
    print("PASS", folder / "results.json")
