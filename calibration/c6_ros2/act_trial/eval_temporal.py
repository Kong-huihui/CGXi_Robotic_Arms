"""Compare offline RGB replays and saved forecasts. No camera, SDK or controller."""
import argparse
import json
from pathlib import Path

import numpy as np

from temporal import CHUNK


def evaluate(job, reference):
    report = json.loads((job/"replay_report.json").read_text())
    if report["stopped"] or report["hardware_writes"]:
        raise ValueError("expected a completed offline RGB replay")
    rows = [json.loads(line) for line in (job/"predictions.jsonl").read_text().splitlines()]
    if [r["index"] for r in rows] != list(range(report["predictions"])):
        raise ValueError("incomplete replay")
    with np.load(reference/(report["episode"]+".npz"), allow_pickle=False) as f:
        target = f["target"]
    previous = json.loads((reference/"overlap_eval.json").read_text())
    previous, = [r for r in previous if r["episode"] == int(report["episode"][3:]) and r["delay"] == 1]
    n = previous["compared"]
    if not CHUNK < n <= len(rows) <= len(target):
        raise ValueError("reference interval not covered")
    selected = np.asarray([r["action"] for r in rows])
    windows = np.asarray([r["actions"] for r in rows])
    # Independent check of the native streaming update against the closed form.
    weights = np.exp(-.01*np.arange(CHUNK))
    for i, action in enumerate(selected):
        origins = np.arange(max(0, i-CHUNK+1), i+1)
        expected = np.average(windows[origins, i-origins], weights=weights[:len(origins)], axis=0)
        np.testing.assert_allclose(action, expected, rtol=2e-6, atol=2e-5)
    selected[:, 6] = selected[:, 6].clip(.05, 145.)
    delta = abs(selected[:n]-target[:n])
    joint = selected[:n,:6]
    d2 = np.mean(np.diff(joint, n=2, axis=0)**2)**.5
    times = [r["latency_ms"] for r in rows[32:]]
    return dict(job=job.name, **report, compared=n, old_rms_d2_deg=previous["overlap"]["rms_d2_deg"],
                rms_d2_deg=d2, reduction_percent=100*(1-d2/previous["overlap"]["rms_d2_deg"]),
                joint_mae_deg=delta[:,:6].mean(), gap_mae_mm=delta[:,6].mean(),
                max_single_step_deg=abs(np.diff(joint,axis=0)).max(),
                max_four_step_deg=abs(joint[4:]-joint[:-4]).max(),
                warm_model_ms_p50_p99=np.percentile(times,[50,99]).tolist())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("jobs", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps([evaluate(job,args.reference) for job in args.jobs], indent=2, allow_nan=False))
