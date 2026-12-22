"""Audit a completed offline measured-pick run against the held pose and ROS trace."""
import json
from pathlib import Path
import sys

import numpy as np


def verify(folder):
    def get(name):
        return json.loads((folder/name).read_text())

    result = get("flat-pick.json")
    full = get("flat-path.json")
    held = get("held-path.json")
    session = result["session"]
    assert result["simulation_only"] and full["simulation_only"] and held["simulation_only"]
    assert held["session"] == full["session"] == session
    assert held["control_hz"] == full["control_hz"] == 20
    raw = [json.loads(s) for s in (folder/(session+".jsonl")).read_text().splitlines()]
    assert len(raw) == len(full["points"]) == result["points"]
    assert result["physics_steps"] == 12*len(raw) and result["frames"] == 3*len(raw)
    for i, (fb, pt) in enumerate(zip(raw, full["points"])):
        assert fb["tick"] == i and fb["physics_step"] == 12*(i+1)
        assert pt["issue_ms"] == 50*(i+1) and fb["pico"]["phase"] == pt["phase"]
        np.testing.assert_allclose(fb["received_deg_m"][0], [*pt["joints_deg"],pt["gap_mm"]/1000],
                                   rtol=0,atol=1e-9)
    points = held["points"]
    n = len(points)
    assert points[0]["phase"] == "lift" and points[-1]["phase"] == "rest"
    anchor = held["initial"]
    assert anchor["phase"] == "grip" and anchor["issue_ms"] == 0
    assert held["latched_target_register"] == 339 and held["measured_register"] == 345
    np.testing.assert_allclose(anchor["tip_world_mm"],result["measured_tip_mm"],atol=.015)
    for i,(pt,orig) in enumerate(zip(points,full["points"][-n:])):
        assert pt == dict(orig,issue_ms=50*(i+1))
    by_phase = {p:[r for r in raw[-n:] if r["pico"]["phase"]==p]
                for p in ("lift","carry","lower","open","retreat","rest")}
    assert all(by_phase.values())
    moving = by_phase["lift"]+by_phase["carry"]+by_phase["lower"]
    assert all(r["pico"]["contacts"] for r in moving)
    assert all(r["pico"]["table"] for r in by_phase["open"])
    assert all(not r["pico"]["table"] for r in by_phase["carry"])
    assert all(r["pico"]["table"] and not r["pico"]["contacts"]
               for r in by_phase["retreat"]+by_phase["rest"])
    gap = np.array([r["feedback"][0]["gap_mm"] for r in moving])
    np.testing.assert_allclose([r["received_deg_m"][0][-1] for r in moving],anchor["gap_mm"]/1000)
    np.testing.assert_allclose(np.array([p["tip_world_mm"] for p in points[39:60]]),
                               np.tile(np.array(anchor["tip_world_mm"])+[0,0,15],(21,1)),atol=.002)
    probe = by_phase["lift"][41:60]
    assert all(not r["pico"]["table"] for r in probe)
    return dict(simulation_only=True,session=session,continuation_points=n,
                grip_target_mm=anchor["gap_mm"], simulated_gap_range_mm=[gap.min(),gap.max()],
                probe_min_rise_mm=min(r["pico"]["delta_mm"][2] for r in probe),
                carry_max_rotation_deg=max(r["pico"]["orientation_error_deg"] for r in by_phase["carry"]),
                release_on_table=True, placement_error_mm=result["placement_error_mm"])


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])),allow_nan=False,indent=2))
