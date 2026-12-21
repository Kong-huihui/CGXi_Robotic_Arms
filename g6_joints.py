"""Send simulated G6 targets in degrees, ordered J1 to J6. No hardware interface."""
import argparse
import json
import math
import os
from pathlib import Path
import time

LIVE = Path(__file__).resolve().parent / ".isaacsim-local" / "live"
STATE = LIVE / "state.json"
COMMAND = LIVE / "command.json"
SIDES = ("left", "right")
NAMES = tuple(f"G6_joint{i}" for i in range(1, 7))


def write_json(path, data):
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def validate_degrees(values, limits):
    if not isinstance(values, (list, tuple)) or len(values) != 6:
        raise ValueError("Provide six angles in degrees, J1 through J6.")
    for i, (value, (lo, hi)) in enumerate(zip(values, limits), 1):
        if type(value) not in (float, int) or not math.isfinite(value) or not lo <= value <= hi:
            raise ValueError(f"J{i} must be between {lo:g} and {hi:g} degrees.")


def read_state():
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
        if 0 <= time.monotonic() - state["updated"] < 3:
            return state
    except FileNotFoundError:
        pass
    raise RuntimeError("No live G6 simulator. Start ./run_g6_live.sh and wait for the control panel.")


def send(*, left=None, right=None, mode="manual"):
    """Send one target or a synchronized pair. A newer target supersedes a pending one."""
    state = read_state()
    targets = {key: list(v) for key, v in zip(SIDES, (left, right)) if v is not None}
    if mode not in ("manual", "demo", "home", "hold") or bool(targets) != (mode == "manual"):
        raise ValueError("Choose either a mode or at least one arm.")
    for side, values in targets.items():
        validate_degrees(values, state[side]["limits"])
    write_json(COMMAND, {"session": state["session"], "mode": mode, "targets": targets,
                         "created": time.monotonic()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for side in SIDES:
        parser.add_argument("--" + side, nargs=6, type=float, metavar="DEG")
    group = parser.add_mutually_exclusive_group()
    for mode in ("demo", "hold", "home", "status"):
        group.add_argument("--" + mode, action="store_const", dest="mode", const=mode)
    args = parser.parse_args()
    try:
        if args.mode and (args.left or args.right):
            parser.error("Choose a mode or joint targets, not both.")
        if args.mode == "status" or not (args.left or args.right or args.mode):
            state = read_state()
            frequency = f"  |  waypoints {state['control_hz']} Hz" if "control_hz" in state else ""
            if "physics_hz" in state:
                frequency += (f" (max {state['max_control_hz']} Hz)  |  physics {state['physics_hz']} Hz"
                              f"  |  display target {state['render_hz']} Hz")
            print(f"{state['mode']}{frequency}  |  degrees  |  J1 to J6")
            if "clearance_mm" in state:
                for key, value in state["clearance_mm"].items():
                    print(f"{key:5} clearance bound {value:.1f} mm  |  required > {state['required_mm'][key]:g} mm")
            for side in SIDES:
                for key in ("target", "actual"):
                    print(f"{side:5} {key:6}", " ".join(f"{v:7.2f}" for v in state[side][key]))
        else:
            send(left=args.left, right=args.right, mode=args.mode or "manual")
            print("Sent to the local Isaac Sim scene.")
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
