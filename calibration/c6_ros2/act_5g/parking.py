"""One operator-requested return. Only park-offline accepts a recorded state."""
import hashlib
import json
import shutil
import sys
from pathlib import Path

PARK = (66.41022236, 2.97061567, 99.44874989, 262.01791013, 24.18696720, 266.32572742)
STEPS = 240
OPEN = 995
GAP = .14499883449693462  # calibrated metres at OPEN


def same_pose(q1, q2):
    return len(q1) == len(q2) == 6 and all(abs(x-y) <= .015 for x, y in zip(q1, q2))


def read_state(path, *, opened=False):
    record, cabinet, row, tip = json.loads(path.read_text())
    if not (record["arm"] == "Right" and row["mode"] == cabinet["mode"] == 103
            and row["moving"] == cabinet["moving"] == cabinet["queue"] == 0
            and row["path_status"] in (0, 10001) and same_pose(record["q_deg"], row["q_deg"])):
        raise RuntimeError("右臂未确认停稳或队列非空。")
    jaw = row["jaw_command"]
    expected = {"0x0200": 1, "0x0201": 1, "0x0202": jaw}
    if not (row["gripper"] == expected and record["gripper"] == [expected, expected]
            and type(jaw) is int and 0 <= jaw <= OPEN):
        raise RuntimeError("未确认空爪到位，未继续回位。")
    if opened and jaw != OPEN:
        raise RuntimeError("空爪全开回读不符。")
    return record, cabinet, tip


def simulate(job, run, record):
    shadow = dict(mode="shadow", writes_enabled=False, initial=[[*record["q_deg"], GAP]],
                  source_time=record["time"])
    (job/"mock").mkdir()
    (job/"mock/shadow.json").write_text(json.dumps(shadow, allow_nan=False))
    log = run("physics", ["bash", "sim_ros2/run.sh", "act-park-check", job])
    folders = [Path(s.split(maxsplit=1)[1]).resolve() for s in log.splitlines()
               if s.startswith("ROS_SIM_OUTPUT ")]
    if len(folders) != 1 or folders[0].parent != job.parents[1]/"ros2":
        raise RuntimeError("未找到本次 Isaac Sim 结果。")
    plan = json.loads((folders[0]/"return.json").read_text())
    session = plan["session"]
    if not (f"ROS_SIM_END {session} points {STEPS+12} received {STEPS+12} " in log
            and "SIM_OK " in log and plan["snapshot"] == record["time"]
            and plan["start"] == record["q_deg"] and plan["frames"] == STEPS
            and plan["contacts"] == [] and plan["physics_steps"] == 12*(STEPS+12)
            and plan["hz"] == 20 and plan["jaw"] == OPEN and same_pose(plan["points"][-1], PARK)):
        raise RuntimeError("本轮仿真与测量不匹配或未通过，未下发回位轨迹。")
    (job/"return.json").write_text(json.dumps(plan, allow_nan=False))
    (job/"session").write_text(session+"\n")


def seal(job):
    root = job.parents[2]
    files = [*job.glob("*.py"), *job.glob("*.sh"), root/"calibration/read_pose.py"]
    files.extend(root/"calibration/c6_ros2"/p for p in (
        "pico_guard.py", "pico_device.py", "parallel_feedback.py", "feedback.py"))
    files.extend(job/p for p in ("request.json", "session", "mock/shadow.json", "snapshot.json",
                                 "return.json", "mock/result.json", "test.log", "check/result.json"))
    with (job/"verified").open("x") as f:
        for path in files:
            print(hashlib.sha256(path.read_bytes()).hexdigest(), " ", path, sep="", file=f)


def park(job, run, replay, eyes):
    offline = replay is not None
    mode = json.loads((job/"request.json").read_text())["mode"]
    if mode != ("park-offline" if offline else "park"):
        raise RuntimeError("wrong return mode")
    sys.path.insert(0, str(job.parents[2]))
    from sim_ros2.table_layout import GOAL, PAPER

    def arm(name):
        if offline and name not in ("preview", "test", "mock"):
            raise RuntimeError("offline job cannot access cabinet")
        cmd = "status" if name == "status" else "park-" + name
        run(name, ["bash", job/"arm.sh", cmd])

    initial = job/"park-read/state.json"
    if offline:
        initial.parent.mkdir()
        shutil.copy2(replay/"status/state.json", initial)
    else:
        arm("read")
    record, cabinet, tip = read_state(initial)
    q = record["q_deg"]
    home = same_pose(q, PARK)
    opening = record["gripper"][-1]["0x0202"] != OPEN
    if not home and not all(abs(tip[i]/1000-GOAL[i]) <= PAPER[i]/2 for i in (0, 1)):
        raise RuntimeError("此回位路径适用于白纸上方的空爪，当前位置不匹配。")
    if home and not opening:
        return "park_offline_complete" if offline else "already_parked"
    changed = False
    try:
        if offline:
            arm("preview")
            # Simulated opening only. The original readback remains untouched.
            for reg in record["gripper"]:
                reg["0x0202"] = OPEN
        elif opening:
            changed = True
            arm("open")
            arm("ready")
            record, after, _ = read_state(job/"park-ready/state.json", opened=True)
            if after != cabinet or not same_pose(record["q_deg"], q):
                raise RuntimeError("张爪期间右臂状态发生变化，未下发回位轨迹。")
        if not home:
            (job/"snapshot.json").write_text(json.dumps([record, cabinet], allow_nan=False))
            simulate(job, run, record)
            arm("test")
            arm("mock")
            if not offline:
                arm("check")
                if eyes.poll() is not None or not all((job/(k+".png")).is_file()
                                                     for k in ("beam", "right_wrist")):
                    raise RuntimeError("回位监看画面不可用，未下发回位轨迹。")
                seal(job)
                changed = True
                arm("move")
    finally:
        if changed:
            arm("status")
    if (job/"stop.request").exists() or (job/"move/stop.request").exists():
        return "stopped"
    if offline:
        return "park_offline_complete"
    end, _, _ = read_state(job/"status/state.json", opened=True)
    if not same_pose(end["q_deg"], PARK):
        raise RuntimeError("结束回读未到达 ACT 训练起点。")
    return "parked"
