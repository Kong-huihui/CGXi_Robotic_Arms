"""Exercise launcher/worker loss with local dummy processes only."""
from pathlib import Path
import subprocess
import sys
import time


def wait_for(path, processes):
    limit = time.monotonic() + 3
    while not path.exists():
        if any(proc.poll() is not None for proc in processes) or time.monotonic() > limit:
            raise RuntimeError(f"missing {path}")
        time.sleep(.01)


def main():
    d = Path("dry")
    (d / "move").mkdir(parents=True)
    with subprocess.Popen(["sleep", "5"]) as launcher, subprocess.Popen(["sleep", "5"]) as worker:
        (d / "launcher.pid").write_text(str(launcher.pid))
        (d / "move/controller.pid").write_text(str(worker.pid))
        (d / "move/begin").touch()
        with subprocess.Popen([sys.executable, "-B", "observer.py", "dry"]) as observer:
            wait_for(d / "observing", (observer, launcher, worker))
            launcher.terminate()
            launcher.wait()
            wait_for(d / "stop.request", (observer, worker))
            worker.terminate()
            worker.wait()
            if observer.wait(timeout=2) or not (d / "would_stop").exists():
                raise RuntimeError("missing stop audit")
    print("test-only launch and worker loss observed")


if __name__ == "__main__":
    main()
