#!/usr/bin/python3 -B
"""Prepare one non-recording C6 trial. Replay never opens cameras or the cabinet."""
import argparse
import fcntl
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import time

from profiles import PROFILES, settings

SRC = Path(__file__).resolve().parent
COLLECT = SRC.parent
C6 = COLLECT.parent
ROOT = C6.parents[1]
CHECK = ROOT / ".isaacsim-local/check"
CALIBRATION = ROOT / "sim_ros2/preview/soft_side_pick/wrist-check.json"
INPUTS = ("beam_site.png", "right_wrist_site.png", "beam_lens.json",
          "right_wrist_lens.json", "depth_mm.npy", "snapshot.json")
RUNTIME = ("arm.py", "bridge.sh", "gate.py", "plan.py", "target_geometry.py", "schedule.py", "profiles.py", "visual.py",
           "tracker.py", "eyes.py", "eyes.sh", "locate.py", "perception.py", "signal_info.c",
           "sigrec.py", "observer.py", "test_observer.py", "launch.py", "isaac_paths.py",
           "status.py", "end_session.py", "regrip.py", "contact_replay.py", "rgb.py")
PYTHON = "/usr/bin/python3"
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", OPENBLAS_NUM_THREADS="1")


def read(path):
    return json.loads(path.read_text())


def write(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False))
    temp.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dependencies():
    paths = [C6 / name for name in (
        "pico_device.py", "pico_guard.py", "parallel_feedback.py", "pico_stream.py",
        "feedback.py", "link.py", "pico_settings.py", "trial.py", "pico.sh", "plan_shadow.py",
        "real_collect/camera.py", "real_collect/camera.sh")]
    paths += [ROOT / name for name in (
        "calibration/clearance.py", "calibration/read_pose.py", "g6_clearance.py",
        "sim_ros2/pico_input.py", "sim_ros2/pico_smoothing.py", "sim_ros2/pico_motion.py",
        "sim_ros2/pico_right.py", "sim_ros2/table_layout.py", "sim_ros2/flat_d455.usda",
        "sim_ros2/preview/soft_side_pick/wrist-check.json", "CGXi_YellowToy_Plush.usda",
        "CGXi_YellowToy_Handoff.usd", "CGXi_DualArm_Plush_Workcell.usd")]
    return paths


def new_job():
    CHECK.mkdir(exist_ok=True, parents=True)
    job = Path(tempfile.mkdtemp(prefix="trial.", dir=CHECK))
    for name in RUNTIME:
        shutil.copyfile(SRC / name, job / name)
    print("JOB", job, flush=True)
    return job


def run(job, label, args, timings):
    start = time.monotonic()
    log = job / f"{label}.log"
    with log.open("x") as fp:
        rc = subprocess.run(args, cwd=job, env=dict(ENV, TMPDIR=str(job)),
                            stdout=fp, stderr=subprocess.STDOUT).returncode
    if rc:
        raise RuntimeError(f"{label} failed ({rc}), {log}\n{log.read_text()[-1200:]}")
    timings[label] = round(time.monotonic() - start, 3)
    print(f"{label} {timings[label]:.3f}s", flush=True)


def inspect_scene(folder, src=SRC):
    """Return a diagnostic only. Never read a previous job's request or execute its scripts."""
    start = time.monotonic()
    result = subprocess.run(
        [PYTHON, "-B", src / "locate.py", folder, CALIBRATION, "--review"],
        env=ENV, text=True, capture_output=True, check=True)
    report = json.loads(result.stdout)
    report["process_s"] = round(time.monotonic() - start, 3)
    print("SCENE", json.dumps(report, ensure_ascii=False), flush=True)
    return report


def scan(acquire=None):
    start = time.monotonic()
    job = new_job()
    times = {}
    with ThreadPoolExecutor(2) as pool:
        snapshot = pool.submit(run, job, "idle", ["bash", C6 / "pico.sh", "plan-snapshot"], times)
        if acquire is None:
            run(job, "scan", ["bash", COLLECT / "camera.sh", job, "scan"], times)
        else:
            acquire(job,times)
        # Run as soon as the camera files are closed, overlapping the stationary readback.
        report = inspect_scene(job, job)
        times["scene"] = report["process_s"]
        write(job / "scene.json", report)
        snapshot.result()
    line, = [s for s in (job / "idle.log").read_text().splitlines()
             if s.startswith("PICO_C6_OUTPUT ")]
    source = Path(line.split(" ", 1)[1]).resolve()
    if source.parent != ROOT / ".isaacsim-local/pico-c6" or not source.name.startswith("plan-snapshot."):
        raise ValueError("unexpected snapshot directory")
    result = read(source / "result.json")
    if (result["writes_enabled"] or result["motion_requests"] or result["gripper_writes"]
            or result["feedback_frames"] != 8):
        raise ValueError("incomplete read-only snapshot")
    shutil.copyfile(source / "start.json", job / "snapshot.json")
    times["scan_total"] = round(time.monotonic() - start, 3)
    write(job / "live-scan.json", dict(source=str(source), times=times, finished=time.time(),
                                      started_monotonic=start,
                                      inputs={k: digest(job / k) for k in INPUTS}))
    print("SCAN ONLY", times, job / "beam_site.png", job / "right_wrist_site.png")
    return job,report


def bridge(job, mode, times):
    run(job, mode, ["bash", "bridge.sh", job, mode], times)


def isaac_batch(job,times):
    from isaac_paths import evaluate
    start=time.monotonic()
    log=job/'sim.log'
    with log.open('x') as fp, subprocess.Popen(
            ['bash',COLLECT/'physics.sh',job,'batch'],cwd=job,env=dict(ENV,TMPDIR=str(job)),
            stdin=subprocess.PIPE,text=True,stdout=fp,stderr=subprocess.STDOUT) as sim:
        def physics(ids):
            sim.communicate(ids+'\n')
            if sim.returncode:
                raise RuntimeError(f'Isaac Sim failed, see {log}\n{log.read_text()[-900:]}')
        bridge(job,'plan',times)
        idx=evaluate(job,physics)
    times['plan_and_sim']=round(time.monotonic()-start,3)
    return idx


def regression(job, build, times, force):
    # Only code and calibration are reusable. Never cache a plan or device state.
    cache = CHECK / f"trial-regression-{build}.json"
    # A replay and a live scan may finish planning for the same build together.
    # Wait on a separate inode since publishing the result replaces the JSON.
    with cache.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return run_regression(job, build, times, force, cache)


def run_regression(job, build, times, force, cache):
    if not force and cache.exists():
        record = read(cache)
        log = Path(record["log"])
        if (record.get("passed") == build and log.is_file()
                and digest(log) == record.get("sha256")):
            write(job / "regression.json", record)
            print("regression reused", build[:12], flush=True)
            return
    run(job, "observer_test", [PYTHON, "-B", "test_observer.py"], times)
    bridge(job, "test", times)
    record = dict(passed=build, log=str(job / "test.log"), sha256=digest(job / "test.log"))
    write(job / "regression.json", record)
    temp = job / "passed.json"
    write(temp, record)
    temp.replace(cache)


def check_live(job, eyes, opened, times):
    while not (job / "camera.ready").exists():
        if eyes.poll() is not None or (job / "camera.failed").exists():
            raise RuntimeError(f"camera startup failed, see {job}/eyes.log")
        time.sleep(.02)
    times["eyes_ready"] = round((job / "camera.ready").stat().st_mtime - opened, 3)
    bridge(job, "check", times)
    report = read(job / "check/result.json")
    if report["mode"] != "check" or report["acked"] or report["jaw_writes"]:
        raise ValueError("expected a read-only check")


def panel_trial(job, panel):
    """Existing single trial. The local button remains the only start event."""
    panel = panel.resolve(strict=True)
    if (read(job / "preparation.json")["mode"] != "trial"
            or panel.parent != ROOT / ".isaacsim-local/real-data"
            or read(panel / "panel.json")["mode"] != "paused"
            or (panel / "panel.closed").exists() or (panel / "stop.request").exists()):
        raise ValueError("not an idle, paused local panel")
    os.kill(int((panel / "panel.pid").read_text()), 0)
    with (job / "observer.log").open("x") as fp:
        observer = subprocess.Popen([PYTHON, "-Bu", "observer.py", "monitor"], cwd=job,
                                    stdout=fp, stderr=subprocess.STDOUT, start_new_session=True, env=ENV)
        try:
            result = subprocess.run([PYTHON, "-Bu", "launch.py"], cwd=job,
                                    env=dict(ENV, DATA=str(panel), OBSERVER_PID=str(observer.pid)))
        finally:
            (job / "cancel_observer").touch()
            observer.wait()
    if observer.returncode or not (job / "status/state.json").exists():
        raise RuntimeError(f"review independent halt verification in {job}/observer.log")
    if (job / "move/regrip_end.json").exists():
        return finish_regrip(job, panel, result)
    result.check_returncode()
    events = read(job / "move/times.json")
    summary = read(job / "ready.json")
    summary.update(operator=events["click"] - summary["ready_wall"],
                   click_to_motion=events["joint_motion"] - events["click"],
                   click_to_end=events["phase_done"] - events["click"])
    write(job / "timing.json", summary)


def finish_regrip(job, panel, result):
    """Verify a stationary hold independently, without reporting a transfer."""
    outcome = read(job / "move/regrip_end.json")
    _, cabinet, row, _ = read(job / "status/state.json")
    stable = not row["moving"] and not cabinet["queue"] and row["mode"] == 103
    held = bool(result.returncode == 0 and outcome.get("acknowledged") and outcome.get("held")
                and stable and row["gripper"]["0x0201"] == 2
                and row["jaw_command"] == outcome.get("command"))
    label = "已原位补夹，夹持稳定" if held else "夹持未确认，需核对"
    write(job / "regrip_summary.json", dict(outcome=outcome, verified_held=held,
          stationary=stable, transfer_complete=False, final=row["gripper"]))
    st = read(panel / "panel.json")
    if st["folder"] == str(job) and st["mode"] == "paused":
        st.update(label=label, message="右臂尚未回位。请勿伸入工作区。",
                  detail=f"独立回读状态 {row['gripper']['0x0201']}  ·  未继续搬运  ·  不录制")
        write(panel / "panel.json", st)
    print("REGRIP", label, row["gripper"], flush=True)
    result.check_returncode()
    if not held:
        raise RuntimeError("grasp not confirmed by independent readback")


def validate_mock(job):
    report = read(job / "mock/result.json")
    if report["mode"] != "mock" or report["acked"] != 1028 or not report["held_seen"]:
        raise ValueError("incomplete mock transfer")
    return report


def prepare(args):
    start = time.monotonic()
    replay = args.command == "replay"
    isaac = getattr(args, "isaac", False)
    if isaac:
        args.online = True
    settings(args.profile, args.edge_deg)
    request = dict(profile=args.profile, edge_deg=args.edge_deg, online=args.online,
                   paced=replay and args.paced)
    if isaac:
        request.update(isaac=True, sample=getattr(args,"episode",None) or getattr(args,"sample",1))
    if args.command == "trial" and args.regrip_once:
        request["regrip_once"] = True
    if args.command == "trial" and getattr(args,"episode",None):
        request["episode"] = args.episode
    source = args.folder.resolve(strict=True)
    if replay:
        job = new_job()
        (job / "replay").touch()
        for name in INPUTS:
            shutil.copyfile(source / name, job / name)
        times = {}
    else:
        job = source
        if job.parent != CHECK or not job.name.startswith("trial.") or (job / "replay").exists():
            raise ValueError("expected a new live scan, never a replay")
        scan_info = read(job / "live-scan.json")
        if any(digest(job / k) != scan_info["inputs"][k] for k in INPUTS):
            raise ValueError("scan changed")
        if any(digest(job / k) != digest(SRC / k) for k in RUNTIME):
            raise ValueError("trial software changed since scan")
        times = scan_info["times"]
        times["review"] = round(time.time() - scan_info["finished"], 3)
    # Each scan belongs to a single preparation. Don't resubmit an old button or old result.
    with (job / "request.json").open("x") as fp:
        json.dump(request, fp, allow_nan=False)
    hashes = {name: digest(job / name) for name in RUNTIME}
    hashes.update({str(p): digest(p) for p in dependencies()})
    hashes[str(SRC / "prepare.py")] = digest(SRC / "prepare.py")
    if isaac:
        for path in (COLLECT/'physics.py',COLLECT/'physics.sh',ROOT/'sim_ros2/check_table_batch.py',
                     ROOT/'sim_ros2/plan_table_batch.py',ROOT/'sim_ros2/flat_toy.py',
                     ROOT/'sim_ros2/preview/beam_camera_100/03.usda',
                     ROOT/'sim_ros2/preview/beam_camera_100/layers/up.usdc'):
            hashes[str(path)]=digest(path)
    build = hashlib.sha256(json.dumps([args.online, isaac, hashes], sort_keys=True).encode()).hexdigest()
    for name in (*INPUTS, "request.json"):
        hashes[name] = digest(job / name)
    eyes = None
    try:
        if not replay:
            with (job / "eyes.log").open("x") as fp:
                opened = time.time()
                eyes = subprocess.Popen(["bash", "eyes.sh", job], cwd=job, env=ENV,
                                        stdout=fp, stderr=subprocess.STDOUT)
        with ThreadPoolExecutor(4) as pool:
            cc = pool.submit(run, job, "signal", ["gcc", "-fPIC", "-shared", "-O2",
                             "-o", "signal_info.so", "signal_info.c", "-pipe"], times)
            run(job, "locate", [PYTHON, "-B", "locate.py", job, CALIBRATION], times)
            print("TARGET", read(job / "target.json"), flush=True)
            if isaac:
                idx=isaac_batch(job,times)
                for name in ("plan/selection.json",f"sim/{idx:02}.json",f"plan/{idx:02}.json",f"plan/{idx:02}.usda"):
                    hashes[name]=digest(job/name)
            else:
                bridge(job, "plan", times)
            mock = None if args.online and (not isaac or replay) else pool.submit(bridge, job, "mock", times)
            tests = pool.submit(regression, job, build, times, args.regression)
            if not replay:
                check_live(job, eyes, opened, times)
            if mock is not None:
                mock.result()
            tests.result()
            cc.result()
        plan = read(job / "plan/direct.json")
        if args.online:
            if not plan.get("online") or "points" in plan:
                raise ValueError("online job must have only key poses")
        if mock is not None:
            validate_mock(job)
        if any(digest(job / k) != v for k, v in hashes.items()):
            raise ValueError("input or code changed during preparation")
        if not replay:
            if eyes.poll() is not None or not (job / "camera.ready").exists():
                raise RuntimeError("camera preview exited")
        if args.command == "trial":
            (job / "token").write_text(secrets.token_hex(16))
            if mock is not None:
                hashes["mock/result.json"] = digest(job / "mock/result.json")
            for name in ("token", "target.json", "registration.json", "plan/direct.json",
                         "regression.json", "check/result.json", "signal_info.so",
                         "live-scan.json"):
                hashes[name] = digest(job / name)
            (job / "verified").write_text("".join(f"{v}  {k}\n" for k, v in hashes.items()))
        times["prepare"] = round(time.monotonic() - start, 3)
        write(job / "preparation.json", dict(mode=args.command, timing_s=times,
              build=build, target=plan["site"], pick_mm=plan["pick_mm"], drop_mm=plan["drop_mm"],
              online=args.online, preplanned_points=len(plan.get("points", [])), finished=time.time()))
        print("PREPARED", args.command, times, flush=True)
        if replay and args.online:
            # A test consumer starts AFTER preparation, with no access to a nominal path.
            execution = {}
            bridge(job, "mock", execution)
            report = validate_mock(job)
            write(job / "online-replay.json", dict(execution_s=execution["mock"], **report))
            print("WINDOWS", report["solve"], "LOOP", report["tick"], flush=True)
        if args.command == "trial":
            panel_trial(job, args.panel)
    finally:
        if eyes is not None:
            (job / "camera.end").touch()
            if eyes.wait():
                raise RuntimeError(f"camera failed, see {job}/eyes.log")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="analyse saved camera inputs locally, no hardware")
    inspect.add_argument("folder", type=Path)
    commands.add_parser("scan", help="real cameras and read-only start snapshot, no movement")
    for name, desc in [("replay", "offline images + simulated cabinet only"),
                       ("prepare", "live read-only check, close cameras, no movement"),
                       ("trial", "REAL one-shot motion after a local click, no recording")]:
        p = commands.add_parser(name, help=desc)
        p.add_argument("folder", type=Path, help="saved input folder for replay, new scan otherwise")
        p.add_argument("--profile", choices=PROFILES, required=True)
        p.add_argument("--edge-deg", type=float, required=True)
        p.add_argument("--regression", action="store_true", help="rerun full fault suite even if unchanged")
        p.add_argument("--online", action="store_true",
                       help="sparse pose checks, then rolling IK without a full nominal path")
        p.add_argument("--isaac",action="store_true",help="batch-test variants in PhysX before rolling IK")
        if name == "replay":
            p.add_argument("--paced", action="store_true", help="clock mock feedback at 20 Hz")
            p.add_argument("--sample", type=int, default=1, help="episode index for Isaac motion variation")
        if name == "trial":
            p.add_argument("--panel", type=Path, required=True)
            p.add_argument("--regrip-once", action="store_true",
                           help="supervised grasp dwell or lift, agent checks live views before one jaw adjustment")
    args = parser.parse_args()
    if args.command == "inspect":
        inspect_scene(args.folder.resolve(strict=True))
    elif args.command == "scan":
        scan()
    else:
        prepare(args)


if __name__ == "__main__":
    main()
