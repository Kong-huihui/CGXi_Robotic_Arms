"""Validate a stationary empty-jaw opening or apply it before measuring the return."""
import ctypes as ct
import json
import os
from pathlib import Path
import sys
import time

import numpy as np
from pxr import Usd
from parallel_feedback import snapshot
from pico_device import ReadOnly, STOPPED
from pico_guard import Guard, Q_TOL, Request, require
from read_pose import check, connection
from parking import OPEN, read_state


def opening(guard, initial):
    g = guard
    require(g.held_at is None and not g.dropped and g.jaw_since is None
            and g.command_reg == g.jaw == initial and g.curve.register(145.) == OPEN,
            "jaw changed")
    prev = g.actual.copy()
    for width in np.linspace(g.width, g.curve.mm(OPEN), 151):
        nxt = prev.copy()
        nxt[0, 6] = width/1000
        for model in g.models:
            model.segment(prev, nxt, "stationary empty opening")
        prev = nxt
    return [g.curve.register(mm) for mm in (140., 145.) if g.curve.register(mm) > initial]


def live(stage, out, ref, status, initial, sdk, handle, log):
    device = ReadOnly(stage, sdk, handle, grasp=True)
    g = device.guard
    require(device.status == status and np.max(abs(g.actual[0, :6]-ref["q_deg"])) <= Q_TOL,
            "pose changed")

    def sample():
        device.sample_bus()
        row = device.read()
        row["received"] = time.monotonic()
        print(json.dumps(row), file=log)
        require(row["mode"] == 103 and not row["moving"] and row["path_status"] in STOPPED
                and np.max(abs(np.subtract(row["q_deg"], ref["q_deg"]))) <= Q_TOL,
                "arm changed")
        g.feedback(row, running=False)
        return row

    for _ in range(3):
        snapshot(device)
    goals = opening(g, initial)
    sdk.cr_set_int16RegValue.argtypes = [ct.c_int, ct.c_uint, ct.c_uint, ct.POINTER(ct.c_int)]
    for j, goal in enumerate(goals):
        sample()
        require(not g.dropped and g.held_at is None and g.jaw_since is None
                and g.command_reg == g.jaw < goal <= OPEN, "open only")
        device.idle(g.actual[0, :6])
        device.free_slot()
        request = Request("jaw", tuple(g.actual[0, :6]), goal)
        for model in g.models:
            model.segment(g.actual, request.point(g.curve), "open")
        if (out.parent/"stop.request").exists():
            return
        check(sdk.cr_set_int16RegValue, handle, 103, 1, (ct.c_int*1)(goal))
        g.record_goal(request, j)
        print("OPEN_ACK", goal, flush=True)
        for _ in range(70):
            time.sleep(.05)
            sample()
            if g.jaw_since is None and g.held_at is None and not g.dropped:
                break
        else:
            raise RuntimeError("opening not confirmed")
        time.sleep(.25)
    for _ in range(16):
        time.sleep(.08)
        row = sample()
        require(row["gripper"]["0x0201"] == 1 and g.held_at is None and g.command_reg == OPEN,
                "opening not confirmed")
    device.idle(g.actual[0, :6])
    device.free_slot()
    print("OPEN_VERIFIED", g.jaw, g.width)


def main():
    out = Path(os.environ["OUT"])
    job = out.parent
    require(sys.argv[1:] == [out.name], "wrong jaw mode")
    mode = json.loads((job/"request.json").read_text())["mode"]
    ref, status, _ = read_state(job/"park-read/state.json")
    initial = ref["gripper"][-1]["0x0202"]
    stage = Usd.Stage.Open("sim_ros2/flat_d455.usda")
    if out.name == "park-preview" and mode == "park-offline":
        g = Guard(stage, ref, status, grasp=True)
        row = json.loads((job/"park-read/state.json").read_text())[2]
        row["received"] = time.monotonic()
        g.feedback(row, running=False)
        print("SIMULATED_OPEN", initial, opening(g, initial))
        return
    require(out.name == "park-open" and mode == "park" and initial < OPEN, "invalid opening")
    with connection() as (sdk, handle), (out/"trace.jsonl").open("x", buffering=1) as log:
        live(stage, out, ref, status, initial, sdk, handle, log)


if __name__ == "__main__":
    main()
