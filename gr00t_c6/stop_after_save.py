"""Stop the live expanded run once its two-epoch checkpoint is committed.

Run once with system python3 in the server project. The process handle pins
the current trainer only. A later resume is unaffected by this watcher.
"""
import fcntl
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys


TAG = "c6_nailong_20261218_4ep"
STEP = 33047
OUT = Path("outputs", TAG)
LOGS = Path("logs")


def check_checkpoint(folder, step):
    state = json.loads((folder / "trainer_state.json").read_text())
    if state["global_step"] != step:
        raise ValueError("Checkpoint step mismatch")
    index = json.loads((folder / "model.safetensors.index.json").read_text())
    shards = set(index["weight_map"].values())
    if not shards or sum((folder / name).stat().st_size for name in shards) < index["metadata"]["total_size"]:
        raise ValueError("Incomplete model weights")
    for name in ("optimizer.pt", "scheduler.pt", "rng_state.pth", "processor_config.json",
                 "config.json", "statistics.json", "experiment_cfg/half_epochs.json"):
        if not (folder / name).stat().st_size:
            raise ValueError(f"Missing data in {name}")


def watch(pid):
    if Path.cwd() != Path("/home/operator/CGxi"):
        raise ValueError("Unexpected project root")
    lock = (LOGS / f"{TAG}.stop.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    fd = os.pidfd_open(pid)
    poller = select.poll()
    poller.register(fd, select.POLLIN)
    cmd = subprocess.check_output(["ps", "-ww", "-p", str(pid), "-o", "args="], text=True).split()
    if (pid != int((LOGS / f"{TAG}.pid").read_text())
            or str(LOGS.resolve() / "nailong_200.py") not in cmd
            or cmd[cmd.index("--output-dir") + 1] != str(OUT.resolve())):
        raise ValueError("Wrong trainer")
    plan = json.loads((OUT / "experiment_cfg/half_epochs.json").read_text())
    saves = [c for c in plan["checkpoints"] if c["epoch"] <= 2]
    if (saves[-1]["epoch"], saves[-1]["step"]) != (2.0, STEP):
        raise ValueError("Unexpected plan")
    with (LOGS / f"{TAG}.log").open("rb") as log:
        if (OUT / f"checkpoint-{STEP}").exists():
            raise ValueError("Target already present at startup")
        log.seek(0, 2)
        print(f"ARMED pid={pid} step={STEP} offset={log.tell()}", flush=True)
        tail = b""
        while True:
            tail += log.read()
            if f"C6_SAVED epoch=2.0 step={STEP}\n".encode() in tail:
                check_checkpoint(OUT / f"checkpoint-{STEP}", STEP)
                signal.pidfd_send_signal(fd, signal.SIGTERM)
                if not poller.poll(30000):
                    raise TimeoutError("Trainer did not exit")
                print(f"STOPPED pid={pid} checkpoint={STEP}", flush=True)
                for c in saves:
                    check_checkpoint(OUT / c["path"], c["step"])
                print("VERIFIED", [c["step"] for c in saves], flush=True)
                return
            tail = tail[-160:]
            if poller.poll(100 if b"C6_STEP step=33047 " in tail else 400):
                raise RuntimeError("Trainer exited before the target save")


if __name__ == "__main__":
    watch(int(sys.argv[1]))
