"""Run one ACT session in a detached systemd user scope."""
import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from temporal import LIMIT, PROFILE

SRC = Path(__file__).resolve().parent
ROOT = SRC.parents[2]
CHECK = ROOT / ".isaacsim-local/check"
UNIT = "cgxi-c6-act.scope"
LAST = CHECK / "act-service.last"


def unit_state():
    report = subprocess.check_output(
        ["systemctl", "--user", "show", UNIT, "--no-pager",
         "-p", "ActiveState,SubState,InvocationID,ControlGroup"], text=True)
    return dict(line.split("=", 1) for line in report.splitlines() if "=" in line)


def inspect(stop=False):
    unit = unit_state()
    print(json.dumps(unit))
    if not LAST.is_file():
        return
    job = Path(LAST.read_text().strip())
    if job.parent != CHECK or not job.name.startswith("act40."):
        raise SystemExit("Invalid ACT job path")
    print("ACT_JOB", job)
    owner = job / "owner.json"
    active = unit["ActiveState"] in ("active", "activating", "deactivating")
    if active and (not owner.exists() or
                   json.loads(owner.read_text())["invocation"] != unit["InvocationID"]):
        raise SystemExit("Session is starting. Check the active job again.")
    if stop and active:
        (job / "stop.request").touch()
        print("STOP_REQUESTED")
    for name in ("request.json", "owner.json", "result.json"):
        path = job / name
        if path.is_file():
            print(path.read_text().strip())
    if not (job / "result.json").exists() and (job / "session.jsonl").exists():
        lines = (job / "session.jsonl").read_text().splitlines()
        if lines:
            print(lines[-1])


def main():

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("check", "move", "status", "stop"))
    parser.add_argument("--attended", action="store_true",
                        help="Confirm operator attendance and clear workcell for this single move")
    args = parser.parse_args()
    if args.attended != (args.mode == "move"):
        parser.error("move requires --attended, which is valid only for move")
    if args.mode in ("status", "stop"):
        return inspect(stop=args.mode == "stop")
    worker = ["/usr/bin/python3", "-Bu", str(SRC / "worker.py"), args.mode]
    if args.attended:
        worker.append("--attended")
    os.umask(0o077)
    job = Path(tempfile.mkdtemp(prefix="act40.", dir=CHECK))
    request = dict(mode=args.mode, backend="cgxi_5g", attended=args.attended, unit=UNIT, client_pid=os.getpid(), client_parent=os.getppid())
    if args.mode not in ("park", "park-offline"):
        request.update(profile=PROFILE, step_limit=LIMIT)
    (job / "request.json").write_text(json.dumps(request))
    # Keep the project's bwrap execution context. No controlling terminal,
    # shared pipes, persistent configuration, or automatic restart.
    cmd = ["systemd-run", "--user", "--scope", "--collect", "--unit=" + UNIT,
           "--expand-environment=no", "--", *worker]
    with (job / "service.log").open("x") as log:
        proc = subprocess.Popen(cmd, cwd=job, start_new_session=True, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT)
    print("ACT_JOB", job, flush=True)
    while not (job / "owner.json").exists():
        if proc.poll() is not None:
            print((job / "service.log").read_text()[-1400:])
            raise SystemExit(proc.returncode)
        time.sleep(.02)


if __name__ == "__main__":
    main()
