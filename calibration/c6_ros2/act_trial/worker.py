"""One ACT user-service invocation. Run through run.py."""
import argparse
import json
import hashlib
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from run import UNIT, unit_state
from parking import PARK
from temporal import CHUNK

SRC = Path(__file__).resolve().parent
ROOT = SRC.parents[2]
CHECK = ROOT / ".isaacsim-local/check"
MODEL = CHECK / "c6_act_real30_20261218"
WORK = ROOT / "act_experiment/work"


def comm(pid):
    try:
        return Path(f"/proc/{pid}/comm").read_text().strip()
    except OSError:
        return None


class StopRequested(InterruptedError):
    pass


def session(job, invocation):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("offline", "replay", "observe", "check", "move",
                                         "park", "park-offline"))
    parser.add_argument("--replay", type=Path, help="prior late-contact job for the regression test")
    parser.add_argument("--episode", type=Path)
    args = parser.parse_args()
    if (args.mode in ("offline", "park-offline")) != bool(args.replay):
        parser.error("use --replay JOB only with offline or park-offline")
    os.umask(0o077)
    print("ACT_JOB", job, flush=True)
    ipc = job / "ipc"
    ipc.mkdir()
    for name in ("arm.sh", "arm.py", "act_feedback.py", "eyes.sh", "eyes.py",
                 "rgb_act.py", "replay.py", "status.py", "grip_review.py"):
        shutil.copy2(SRC / name, job)
    if args.mode not in ("park", "park-offline"):
        experiment = ROOT / "act_experiment/c6_real"
        for src in (experiment/"terminal.py", experiment/"continuous109/end109.safetensors",
                    SRC/"temporal.py", SRC/"streaming.py"):
            shutil.copy2(src, job)
        digest = hashlib.sha256((job/"end109.safetensors").read_bytes()).hexdigest()
        if digest != "7277e328daa5b15a5ee77703e40757643f0a0b2b0c903c0ac527956d52ae224d":
            raise RuntimeError("wrong epoch-109 termination head")
    recorder = SRC.parent / "real_collect/visual_trial"
    shutil.copy2(recorder / "sigrec.py", job)
    subprocess.run(["gcc", "-pipe", "-fPIC", "-shared", "-O2", "-o", job/"signal_info.so",
                    recorder/"signal_info.c"], env=dict(os.environ, TMPDIR=str(job)), check=True)
    sys.path.insert(0, str(job))
    import sigrec

    def note(event, **details):
        with (job / "session.jsonl").open("a") as f:
            print(json.dumps(dict(time=time.time(), event=event, **details)), file=f)

    def stop(signum, frame):
        (job / "stop.request").touch()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    sigrec.install(job / "session.signal")
    parent = os.getppid()
    names = {parent: comm(parent), os.getpid(): comm(os.getpid())}
    note("begin", pid=os.getpid(), parent=parent, parent_name=names[parent], mode=args.mode,
         invocation=invocation, cgroup=Path("/proc/self/cgroup").read_text().strip())
    services = {}

    def record_signals():
        for path in job.glob("**/*.signal"):
            for sec, ns, pid, ppid, sig, code, sender, uid in sigrec.records(path):
                note("signal", file=str(path.relative_to(job)), sec=sec, ns=ns, pid=pid, parent=ppid,
                     signal=sig, code=code, sender=sender, uid=uid, known_role=names.get(sender),
                     sender_comm_at_review=comm(sender))
                print(f"SIGTERM {path.name} sender={sender} receiver={pid}", flush=True)

    def start(name, argv, env=None):
        with (job / (name + ".log")).open("x") as stream:
            child = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT)
        names[child.pid] = name
        note("started", name=name, pid=child.pid)
        return child

    def run(name, argv, env=None):
        if name != "status" and (job / "stop.request").exists():
            raise StopRequested("session stop requested")
        return finish(name, start(name, argv, env))

    def finish(name, proc):
        code = proc.wait()
        note("finished", name=name, pid=proc.pid, code=code)
        log = (job / (name + ".log")).read_text()
        print(log[-1800:] if code else log[-460:], flush=True)
        if code:
            if name == "move" and (job/"move/fault.json").exists():
                fault = json.loads((job/"move/fault.json").read_text())
                if fault.get("error") == "joint rate" and fault.get("axes"):
                    reference = "实测角度" if fault["reference"] == "measured" else "上一目标"
                    axes = "、".join(map(str, fault["axes"]))
                    raise RuntimeError(f"已执行 {fault['progress']} 步。第 {axes} 轴相对{reference}超出单周期允许变化，未下发该点。")
            failure = next((line for line in log.splitlines() if line.startswith("bwrap:")), None)
            if failure:
                raise RuntimeError(f"{name} 阶段隔离环境启动失败，{failure}")
            raise subprocess.CalledProcessError(code, argv)
        return log

    def arm(mode):
        run(mode, ["bash", job/"arm.sh", mode])

    if args.mode == "offline":
        shutil.copy2(SRC/"test_feedback.py", job)
        replay = job / "replay"
        replay.mkdir()
        for source in ("snapshot.json", "move/trace.jsonl", "move/fault.json"):
            shutil.copy2(args.replay / source, replay)
        shutil.copy2(job / "replay/snapshot.json", job)
        shutil.copy2(args.replay / "preview.json", job)
        try:
            arm("test")
            arm("mock")
            note("offline_complete")
        finally:
            record_signals()
        return "offline_complete"

    try:
        if args.mode in ("park", "park-offline"):
            from parking import park
            for name in ("parking.py", "park_arm.py", "park_jaw.py", "park_physics.py", "park_route.py"):
                shutil.copy2(SRC / name, job)
            if args.mode == "park":
                services["eyes"] = start("eyes", ["bash", job/"eyes.sh", job])
            return park(job, run, args.replay, services.get("eyes"))
        env = dict(os.environ, LOCAL_ACT_OUT=str(MODEL), HOME=str(WORK/"home"), TMPDIR=str(WORK/"tmp"),
                   XDG_RUNTIME_DIR=str(WORK/"xdg"), XDG_CACHE_HOME=str(WORK/"cache"), TORCH_HOME=str(WORK/"torch"),
                   HF_HOME=str(WORK/"hf"), HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                   PYTHONNOUSERSITE="1", CUDA_CACHE_PATH=str(WORK/"cuda"), OMP_NUM_THREADS="4",
                   OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="4")
        for key in ("PYTHONPATH","PYTHONHOME","CONDA_PREFIX","VIRTUAL_ENV"):
            env.pop(key, None)
        policy = [ROOT/"act_experiment/.env/bin/python", "-Bu", job/"rgb_act.py"]
        if args.mode == "replay":
            run("replay", ["bwrap", "--unshare-net", "--ro-bind", "/", "/", "--dev-bind", "/dev", "/dev",
                           "--proc", "/proc", "--bind", job, job, "--bind", WORK, WORK, "--chdir", ROOT,
                           *policy[:-1], job/"replay.py", args.episode], env)
            return "stopped" if (job / "stop.request").exists() else "replay_complete"
        services["eyes"] = start("eyes", ["bash", job/"eyes.sh", job])
        # Model loading needs neither a cabinet connection nor an observation.
        # Only publish the snapshot to it after validating this session's start.
        if args.mode in ("move", "check"):
            services["policy"] = start("policy", [*policy, "--preload"], env)
        if args.mode == "observe":
            log = run("snapshot", ["bash", "calibration/c6_ros2/pico.sh", "plan-snapshot"])
            folder = next(Path(s.split()[1]) for s in log.splitlines() if s.startswith("PICO_C6_OUTPUT "))
            shutil.copy2(folder / "start.json", job / "snapshot.json")
            shutil.copy2(folder / "result.json", job / "measurement.json")
            run("policy", [*policy, "--preview"], env)
            return "read_only_preview"

        def seal(name, paths):
            tmp = job/(name+".tmp")
            with tmp.open("x") as f:
                for path in paths:
                    print(hashlib.sha256(path.read_bytes()).hexdigest(), " ", path, sep="", file=f)
            tmp.replace(job/name)

        moving = args.mode == "move"
        if moving:
            files = [*job.glob("*.py"), *job.glob("*.sh"), job/"signal_info.so", job/"request.json",
                     job/"end109.safetensors", SRC.parent.parent/"read_pose.py",
                     MODEL/"pretrained_model/config.json", MODEL/"pretrained_model/model.safetensors"]
            files.extend(SRC.parent / s for s in ("pico_guard.py","pico_device.py","parallel_feedback.py",
                                                  "parallel_read.py","feedback.py"))
            seal("verified", files)
        if (job/"stop.request").exists():
            raise StopRequested("session stop requested")
        # One locked connection pair from stationary sampling through the last action.
        controller = start(args.mode, ["bash", job/"arm.sh", args.mode])
        note("sampling",name="snapshot",pid=controller.pid)
        deadline = time.monotonic()+40

        def wait_for(path):
            while not path.is_file():
                if (job/"stop.request").exists():
                    raise StopRequested("session stop requested")
                if controller.poll() is not None:
                    if path.is_file():
                        break
                    if (job/"stop.request").exists():
                        raise StopRequested("session stop requested")
                    raise RuntimeError(f"ACT startup failed before {path.name}, see {args.mode}.log")
                if any(p.poll() is not None for p in services.values()) or time.monotonic() > deadline:
                    raise RuntimeError("camera, policy or feedback did not start")
                time.sleep(.005)

        released = False
        try:
            check = job/"check"
            wait_for(check/"snapshot.json")
            r, s = json.loads((check/"snapshot.json").read_text())
            m = json.loads((check/"measurement.json").read_text())
            if not (r["arm"] == "Right" and max(abs(x-y) for x,y in zip(PARK,r["q_deg"],strict=True)) <= .015
                    and r["gripper"][-1] == {"0x0202":995,"0x0201":1,"0x0200":1}
                    and s["queue"] == s["moving"] == 0 and s["mode"] == 103):
                raise RuntimeError("not at the open-jaw training start")
            if not (m["writes_enabled"] is False and m["motion_requests"] == m["gripper_writes"] == 0
                    and m["feedback_frames"] == 8):
                raise RuntimeError("invalid ACT startup measurement")
            for file in ("snapshot.json","measurement.json"):
                shutil.copy2(check/file,job/file)
            (ipc/"snapshot.ready").touch()
            note("snapshot_accepted",name="check")
            wait_for(check/"passed.json")
            if json.loads((check/"passed.json").read_text()) != {"window":CHUNK, "frames":9}:
                raise RuntimeError("incomplete ACT preview")
            note("preview_accepted",name="check")
            if moving:
                if (job/"stop.request").exists():
                    raise StopRequested("session stop requested")
                if any(p.poll() is not None for p in services.values()):
                    raise RuntimeError("camera or policy exited during check")
                seal("launch.verified", [job/"verified", job/"request.json", job/"snapshot.json",
                       job/"measurement.json", job/"preview.json", check/"queries.jsonl",
                       check/"feedback.jsonl", check/"passed.json"])
                released = True
                note("released",name="move",pid=controller.pid)
        finally:
            if (moving and not released) or not (job/"check/passed.json").exists():
                (ipc/"quit").touch()
            try:
                finish(args.mode,controller)
            finally:
                if released:
                    arm("status")
        if (job / "stop.request").exists():
            return "stopped"
        return "sequence_complete" if moving else "check_complete"
    finally:
        (ipc / "quit").touch()
        for name, proc in services.items():
            note("finished", name=name, pid=proc.pid, code=proc.wait())
        record_signals()


def main():
    job = Path.cwd()
    scope = unit_state()
    if (job.parent != CHECK or not job.name.startswith("act40.") or
            not scope.get("InvocationID") or not scope["ControlGroup"].endswith("/" + UNIT) or
            "0::" + scope["ControlGroup"] not in Path("/proc/self/cgroup").read_text().splitlines()):
        raise SystemExit("Use run.py to launch the ACT service.")
    link = job / "last.tmp"
    link.write_text(str(job))
    link.replace(CHECK / "act-service.last")
    invocation = scope["InvocationID"]
    owner = job / "owner.tmp"
    owner.write_text(json.dumps(dict(pid=os.getpid(), invocation=invocation)))
    owner.replace(job / "owner.json")
    result = {"outcome": "error"}
    try:
        result["outcome"] = session(job, invocation)
    except StopRequested:
        result["outcome"] = "stopped"
    except BaseException as exc:
        result["error"] = str(exc)
        raise
    finally:
        result["stop_requested"] = (job / "stop.request").exists()
        result["finished"] = time.time()
        tmp = job / "result.tmp"
        tmp.write_text(json.dumps(result))
        tmp.replace(job / "result.json")


if __name__ == "__main__":
    main()
