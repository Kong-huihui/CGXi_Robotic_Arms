"""Offline review of the 13 December plush target. No robot SDK or runnable motion export."""
import argparse
import json
from pathlib import Path

import numpy as np
from pxr import Usd
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from clearance import ROOT, SCENE, BODIES, ClearanceError, check_path, read_pose, track_frames
from compare import snapshot
from g6_clearance import PAIR_MARGIN, TABLE_MARGIN

DEST = ROOT/"results/plush_review"
# Local position as described by the operator, height approximate. Millimetres.
SURFACE = np.array([600.-370., -540.+390., 800.+100.])
HOVER = SURFACE + [0., 0., 50.]


def load(name):
    return json.loads((ROOT/"inspection"/(name+".json")).read_text())


def replay_force(baseline, repeat):
    """Test recognition of an artificial signal excursion and faults, without motion."""
    if np.max(abs(np.subtract(baseline["q_deg"], repeat["q_deg"]))) > .01:
        raise ValueError("Reference postures do not match")
    scans = [record["diagnostics"]["wrench"] for record in (baseline, repeat)]
    for rows in scans:
        if len(rows) != 21 or any(r["rc"] or r.get("mode") != 0 for r in rows):
            raise ValueError("Incomplete stationary readings")
    values = np.array([[r["raw"] for r in rows] for rows in scans])
    if not np.isfinite(values).all():
        raise ValueError("Bad sample")
    ref = values[0, :, :3].mean(axis=0)
    # A noise-relative test for this stationary bench replay only. This does
    # not identify a safe physical load or issue any command to the controller.
    noise = np.max(np.linalg.norm(values[0, :, :3] - ref, axis=1))
    def flag(row):
        if row.get("rc") != 0 or row.get("mode") != 0 or row.get("duration", 1.) >= .05:
            return "invalid"
        raw = np.asarray(row.get("raw", []))
        if raw.shape != (6,) or not np.isfinite(raw).all():
            return "invalid"
        return "change" if np.linalg.norm(raw[:3] - ref) > 4*noise else "quiet"

    test = scans[1][-1]
    synthetic = values[1, -1].copy()
    synthetic[2] += 10*noise
    assert all(flag(row) == "quiet" for row in scans[1])
    assert flag(dict(test, raw=synthetic)) == "change"
    for fault in (dict(test, rc=4), dict(test, duration=.12), dict(test, raw=[np.nan]*6), {}):
        assert flag(fault) == "invalid"
    return dict(source_times=[baseline["time"], repeat["time"]],
                raw_xyz_means=values[:, :, :3].mean(axis=1).tolist(),
                raw_z_std=values[:, :, 2].std(axis=1).tolist(),
                stationary_samples_per_run=len(scans[0]), synthetic_checks="passed",
                actual_contact=False, physical_stop_verified=False)


def replay_tracking(models, measured, rows, record):
    """Feed synthetic feedback into the same checks as the stationary reader."""
    samples = record["samples"]
    noise = np.asarray([s["q_deg"] for s in samples]) - measured[0, :6]
    gripper = record["gripper"][-1]
    # One spatial interval per virtual tick for the replay only. No motor timing
    # is inferred from the spatial samples or the stationary noise.
    trial = []
    for i, row in enumerate(rows):
        start = i*.05
        trial.append(dict(index=i, started=start, received=start+.018, gripper=gripper,
                          q_deg=row[:6]+noise[i % len(noise)]))
    k = len(rows)//2
    changed = trial[k]["q_deg"].copy()
    changed[0] += .1
    cases = {
        "nominal": (trial, None),
        "joint_deviation": (trial[:k]+[dict(trial[k], q_deg=changed)]+trial[k+1:], "tracking error"),
        "missing_frame": (trial[:k]+trial[k+1:], "unordered"),
        "gripper_missing": (trial[:k]+[dict(trial[k], gripper=None)]+trial[k+1:], "gripper"),
        "late": (trial, "stale"),
    }
    result = dict(source="synthetic motion plus recorded stationary joint residuals",
                  simulated_hz=20, trial_tolerance_deg=.02, fault_index=k,
                  robot_connected=False, physical_stop_tested=False, cases={})
    for name, (observations, cause) in cases.items():
        ticks = iter(i*.05+(.06 if name=="late" and i==k else .02) for i in range(len(rows)))
        checks = track_frames(models, measured, gripper, rows, observations,
                              tolerance_deg=result["trial_tolerance_deg"], clock=lambda: next(ticks))
        accepted = []
        try:
            for check in checks:
                if check.next_index is not None:
                    accepted.append(check.next_index)
        except ValueError as exc:
            if not cause or cause not in str(exc) or accepted != list(range(1, k+1)):
                raise
            if next(checks, None) is not None:
                raise RuntimeError("Unexpected restart after rejected frame")
            result["cases"][name] = dict(blocked=str(exc), last_simulated_target=accepted[-1])
        else:
            if cause or accepted != list(range(1, len(rows))) or check.next_index is not None:
                raise RuntimeError(f"Unexpected tracking result for {name}")
            result["cases"][name] = dict(verified_frames=len(rows), simulated_targets=len(accepted))
    return result


def review(models, measured, start, roll_change, *, hover_only, feedback_record=None):
    w = models[0]
    def frames(q):
        point = measured.copy()
        point[0,:6] = q
        return w.forward(w.angles(point))[0]
    q = measured[0,:6].copy()
    flange = frames(q)[6]
    initial = flange[:3,:3]
    offset = initial.T @ (start/1000 - flange[:3,3])
    rows = [[*q, measured[0,6]*1000]]
    rise = np.r_[start[:2], HOVER[2]]
    segments = [(start, rise, 30), (rise, HOVER, 80)]
    if not hover_only:
        segments.append((HOVER, SURFACE, 25))
    # Spatial samples only. Keep the wrist attitude fixed after the lift.
    for k, (p0, p1, count) in enumerate(segments):
        for t in np.linspace(0, 1, count+1)[1:]:
            target = (p0 + (p1-p0)*t)/1000
            pitch = roll_change * (t if k == 0 else 1.)
            desired = Rotation.from_euler("x", pitch, degrees=True).as_matrix() @ initial

            def residual(v):
                f = frames(v)[6]
                tip = f[:3,3] + f[:3,:3] @ offset
                rot = Rotation.from_matrix(f[:3,:3] @ desired.T)
                return np.r_[tip-target, .25*rot.as_rotvec()]

            result = least_squares(residual, q, gtol=1e-10)
            q = result.x
            if (not result.success or np.linalg.norm(result.fun) > 1e-6
                    or np.any(abs(q) > [360,360,165,360,360,360])):
                raise ValueError("No solution inside the nominal joint ranges")
            rows.append([*q, measured[0,6]*1000])
        if k == 1:
            hover = frames(q)

    summary = dict(world_x_rotation_change_deg=roll_change, geometric_segments=len(rows)-1)
    # Diagnostic samples only. The swept check below covers the intervals.
    points = np.asarray(rows)[:, None, :].copy()
    points[..., 6] /= 1000
    summary["sampled_table_min_mm"] = 1000 * min(
        model.distances(*model.boxes(model.forward(model.angles(point))))[0].min()
        for model in models for point in points
    )
    try:
        check_path(models, rows)
        summary["geometry"] = "passed for both tool rolls"
    except ClearanceError as exc:
        summary["geometry"] = str(exc)
    else:
        if hover_only and feedback_record is not None:
            summary["tracking_replay"] = replay_tracking(models, measured, rows, feedback_record)
    try:
        centre, half = w.boxes(hover[None])
        w.check_self(hover[None], centre, half, None, "hover")
    except ClearanceError as exc:
        summary["hover"] = str(exc)
    return summary, hover


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hover-only", type=Path, metavar="SNAPSHOT",
                        help="Review only the rise and translation from this measured pose")
    args = parser.parse_args()
    hover_only = args.hover_only is not None
    dest = ROOT/"results/hover_only" if hover_only else DEST
    stage = Usd.Stage.Open(str(SCENE))
    start_record = (json.loads(args.hover_only.read_text()) if hover_only
                    else load("20261213_140612_144767"))
    models, measured, tip = read_pose(stage, start_record)
    if hover_only and tip[2] > HOVER[2]:
        raise ValueError("Hover-only review does not allow a downward approach")
    report = dict(status="simulation only, no physical contact",
                  hover_only=hover_only, captured=start_record["time"],
                  required_clearance_mm=dict(table=1000*TABLE_MARGIN, pair=1000*PAIR_MARGIN),
                  measured_tip_mm=tip.tolist(), hover_mm=HOVER.tolist(),
                  estimated_surface_mm=SURFACE.tolist())
    if not hover_only:
        report["force_replay"] = replay_force(load("20261213_140543_717093"), start_record)
    report["initial_orientation"], _ = review(models, measured, tip, 0., hover_only=hover_only)
    report["alternative"], hover = review(models, measured, tip, 9., hover_only=hover_only,
                                          feedback_record=start_record)
    dest.mkdir(exist_ok=True)
    if report["alternative"]["geometry"].startswith("passed"):
        base = hover[0].copy()
        local = np.linalg.inv(base) @ hover
        base[:3, 3] *= 1000
        local[:, :3, 3] *= 1000
        snapshot("Hover_fitted", base, dict(zip(BODIES, local)), HOVER, SURFACE, out=dest)
    text = json.dumps(report, indent=2, allow_nan=False)
    print(text)
    (dest/"review.json").write_text(text+"\n")


if __name__ == "__main__":
    main()
