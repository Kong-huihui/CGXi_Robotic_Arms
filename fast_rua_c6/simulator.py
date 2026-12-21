"""Headless Isaac Sim adapter for the project's four evaluation scenes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import numpy as np
from PIL import Image
import views

ROOT = Path(__file__).resolve().parents[1]
SCENES = ROOT / "sim_ros2/data/nailong_unseen_1218"
LAYOUT = json.loads((SCENES / "layout.json").read_text())
CASES = LAYOUT["cases"]


def render_inputs(out, state, cases=CASES):
    for j, case in enumerate(cases):
        face = case["face"]
        assert np.array_equal(state["links"], views.cache[face]["links"][:-1])
        args = views.matrices(face, state["arms"][j:j+1], state["plush"][j:j+1],
                             state["comp"][j:j+1], np.zeros(1))
        p = views.draw(face)
        raw, _ = p.communicate(args.tobytes())
        if p.returncode:
            raise RuntimeError("RGB render failed")
        Image.frombytes("RGBA", (424, 480), raw).convert("RGB").save(out/f"rgb_{j+1}.png")
    np.save(out/"park.npy", state["arms"][0])


def commands(plans):
    home = [*LAYOUT["initial_q_deg"], LAYOUT["initial_gap_mm"]]
    paths = []
    for plan in plans:
        if "points" in plan:
            assert plan["simulation_only"] and plan["control_hz"] == 20 and plan["physics_hz"] == 240
            points = [[*p["joints_deg"], p["gap_mm"]] for p in plan["points"]]
        else:
            points = [home]  # Keep missing/failed plans stationary, scored as failures.
        paths.append(points)
    n = max(map(len, paths))
    return np.asarray([p + [p[-1]]*(n+16-len(p)) for p in paths], dtype=float), n


def stream(out, engine, limit, batch, policy):
    """Only the next packet is committed. PhysX waits while a decision is pending."""
    env = dict(os.environ, JOB=str(ROOT/".isaacsim-local/check/duo.fDMXwInr"),
               slot="0", VALID_SRC=str(engine), QUERY_STRIDE="16",
               PRED_STEPS=str(limit))
    cmd = ["bash", "-c", 'exec 8>>.isaacsim-local/ros2/simulator.lock; '
           'exec 9>>.isaacsim-local/check/lock; flock -w 90 8 && flock -w 60 9 && '
           'exec bash "$1" table-layout-check',
           "simulate", str(SCENES/"sim_worker.sh")]
    log = out / "isaac.log"
    with log.open("w") as f, subprocess.Popen(cmd, env=env, stdout=f, stderr=subprocess.STDOUT,
                                             cwd=ROOT, start_new_session=True) as proc:
        try:
            deadline = time.monotonic()+180
            step = 0
            folder = None
            while proc.poll() is None:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"Isaac Sim timed out, see {log}")
                if folder is None and log.stat().st_size:
                    with log.open() as src:
                        tag, value = src.readline().strip().split(" ", 1)
                    folder = Path(value)
                    assert tag == "ROS_SIM_OUTPUT" and folder.parent == ROOT/".isaacsim-local/ros2"
                if folder is not None and (folder/"obs.npz").exists():
                    with np.load(folder/"obs.npz") as obs:
                        assert step == int(obs["step"]) and step < limit
                        if not step:
                            np.savez(out/"start.npz", **obs)
                        packet = policy(step, obs)
                        assert packet.shape == (batch, 16, 7) and np.isfinite(packet).all()
                    (folder/"obs.npz").unlink()
                    np.save(folder/"pending.npy", packet)
                    (folder/"pending.npy").rename(folder/"act.npy")
                    step += 16
                    deadline = time.monotonic()+180
                time.sleep(.006)
            if proc.returncode or step < limit:
                raise RuntimeError(f"Isaac Sim failed, see {log}")
        except BaseException:
            if proc.poll() is None:
                import signal
                os.killpg(proc.pid, signal.SIGTERM)
            raise
    print("PhysX", folder, flush=True)
    return folder


def match_start(path, obs):
    with np.load(path) as observed:
        for key in ["arms", "plush", "comp"]:
            np.testing.assert_allclose(obs[key], observed[key], atol=1e-5)


def run(out, plans=None):
    capture = plans is None
    seq, limit = commands([{}]*len(CASES) if capture else plans)
    def policy(step, obs):
        if not step and not capture:
            match_start(out.parent/"start.npz", obs)
        return seq[:,step:step+16]
    folder = stream(out, SCENES/"closed_loop.py", limit, len(CASES), policy)
    if capture:
        with np.load(out/"start.npz") as state:
            render_inputs(out, state)
    else:
        for name in ("results.npz", "contacts.json"):
            shutil.copyfile(folder/name, out/name)
        score(out, plans)


def longest(mask):
    borders = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
    return int(max(borders[1::2]-borders[::2], default=0))


def score(out, plans):
    with np.load(out/"results.npz") as data:
        logs = data["log"]
    contacts = json.loads((out/"contacts.json").read_text())
    rows = []
    for j, (case, plan) in enumerate(zip(CASES, plans)):
        row = dict(id=j+1, face=case["face"], head=case["head"], yaw=case["edge_deg"])
        if "points" not in plan:
            row.update(error=plan["error"], held=False, placed=False)
        else:
            t = logs[:,j]
            start = np.array([case["x_mm"], case["y_mm"]])
            goal = np.array(LAYOUT["goal_mm"])
            xy = start + t[-1,:2]
            z = t[:,2]
            both, table = t[:,5]>0, t[:,4]>0
            duration = longest((z >= 15) & both & ~table)
            on_paper = (abs(xy-goal)<[77.5,95]).all() and table[-1] and not t[-1,6]
            row.update(start_error_mm=round(float(np.linalg.norm(plan["start_mm"][:2]-start)),2),
                       goal_error_mm=round(float(np.linalg.norm(plan["goal_mm"][:2]-goal)),2),
                       highest_mm=round(float(z.max()),2), held_s=duration/20, held=duration>=5,
                       final_error_mm=round(float(np.linalg.norm(xy-goal)),2),
                       placed=bool(duration>=5 and on_paper), unexpected=contacts[j])
        rows.append(row)
        print(row, flush=True)
    (out/"scores.json").write_text(json.dumps(rows, indent=2))


if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    run(dest, None if len(sys.argv) == 2 else json.loads((dest/"plans.json").read_text()))
