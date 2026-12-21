"""One non-contact wrist test. No streamed waypoints, automatic return, or jaw commands."""
import time

import numpy as np

from clearance import grip_ready, pose_issues, read_pose

PERIOD = .05
STEP = .2
SPEED = 1.
ACC = 3.
HOLD = 5
BASELINE = 5  # Check a fixed stationary window before committing the endpoint.
SEND_BUDGET_MS = 25  # Reserve 25 ms for the RPC. A previous reply took 23.39 ms.
CLOSED = {"0x0200": 1, "0x0201": 1, "0x0202": 0}
# Operator-approved suspended starting posture, not a return target.
START = np.array([53.94910, -39.40706, 99.27229, 305.95422, 35.65398, -100.42745])


def vector(q):
    q = np.asarray(q, dtype=float)
    if q.shape != (6,) or not np.isfinite(q).all():
        raise ValueError("invalid six-axis sample")
    return q


def envelope(models, q, goal):
    """Prove the whole joint box, independently of the order of interpolation.

    Cover every possible jaw opening in 32 intervals, each with the entire
    wrist travel and 0.05 degree padding on all six joints. This is in addition
    to, not a substitute for, the actual gap and feedback checks.
    """
    lowest = np.inf
    gaps = np.linspace(.00005, .145, 33)
    for model in models:
        for lo, hi in zip(gaps, gaps[1:]):
            a = model.angles(np.array([[*(q-.05), lo]]))
            b = model.angles(np.array([[*(goal+.05), hi]]))
            transforms = model.forward((a+b)/2)
            centre, half = model.boxes(transforms)
            pad = model.radii @ (abs(b-a)/2)[..., None]
            table, pair = model.distances(centre, half+pad)
            model._require(table, pair, "trial envelope")
            model.check_self(transforms, centre, half+pad, pad, "trial envelope")
            lowest = min(lowest, table.min())
    return 1000*float(lowest)


def validate_start(record, status, *, live):
    issues = pose_issues(record, live=live)
    if issues:
        raise ValueError(", ".join(issues))
    if record["gripper"][1] != CLOSED:
        raise ValueError("trial requires empty, fully closed gripper")
    if (status["model"] != "C6" or status["cabinet"] != 0 or status["mode"] != 103
            or status["moving"] != 0 or status["queue"] != 0 or status["lua"] != 1
            or not 1 <= status["speed"] <= 15):
        raise ValueError("unexpected cabinet, program, speed or motion state")
    if live and (status["bus"] != record["gripper_bus"][1] or status["bus"]["operate"] != 0):
        raise ValueError("cabinet RS485-1 not started or changed")
    return vector(record["q_deg"])


def prepare(stage, record, status, *, live):
    q = validate_start(record, status, live=live)
    if live and np.max(abs(q-START)) > .01:
        raise ValueError("outside the approved start; never reposition automatically")
    goal = q.copy()
    goal[-1] += STEP
    limits = np.asarray(status["limits"], dtype=float)
    if (limits.shape != (2, 6, 3) or not np.isfinite(limits).all()
            or (limits[:,:,0] < SPEED).any() or (limits[:,:,1] >= q-.05).any()
            or (limits[:,:,2] <= goal+.05).any()):
        raise ValueError("invalid normal/reduced joint limits or goal out of range")
    models, origin, tip = read_pose(stage, record)
    end = origin.copy()
    end[0,:6] = goal
    for model in models:
        model.segment(origin, end, "measured start to goal")
    summary = dict(start_deg=q.tolist(), goal_deg=goal.tolist(), gap_mm=1000*origin[0,6],
                   start_tip_mm=tip.tolist(), envelope_table_mm=envelope(models, q, goal))
    return Guard(models, origin, end, status), summary


class Guard:
    max_frames = 120
    prefetch_during_motion = False

    def __init__(self, models, origin, end, status):
        self.models, self.origin, self.end = models, origin, end
        self.status = status
        self.previous = origin
        self.settled = 0
        self.index = 0
        self.last_time = -np.inf
        self.attempted = False
        self.acknowledged = False
        self.in_motion = self.finished = False
        self.last_row = None
        self.trace = []
        self.failed = False

    def check(self, row, due, now):
        if self.failed:
            raise ValueError("trial already blocked")
        self.failed = True
        self.last_row = row
        start, received = row["started"], row["received"]
        if (row["index"] != self.index or not self.last_time < start <= received <= now
                or not due-.001 <= start or not now < min(start, due)+PERIOD):
            raise ValueError("stale, missing or unordered feedback")
        if (row["bus"] != self.status["bus"] or not grip_ready(row["gripper"])
                or row["gripper"] != CLOSED):
            raise ValueError("gripper changed or feedback lost")
        # This K20 logged "Rpc Move Stop!" with mode 100 for cr_move_joint.
        # Never admit pendant motion before acknowledgement, program modes, or a restart.
        mode, moving = row["mode"], row["moving"]
        if (row["speed"] != self.status["speed"] or moving not in (0, 1)
                or mode not in (100, 103) or (mode == 103 and moving)):
            raise ValueError(f"cabinet mode={mode} moving={moving} speed={row['speed']}")
        if mode == 100:
            if not (self.attempted and self.acknowledged) or self.finished:
                raise ValueError("unexpected jog outside acknowledged RPC")
            self.in_motion = True
        elif self.in_motion:
            self.finished = True
        q = vector(row["q_deg"])
        if not self.attempted and (row["mode"] != 103 or row["moving"]
                                   or np.max(abs(q-self.origin[0,:6])) > .003):
            raise ValueError("start changed")
        point = self.origin.copy()
        point[0,:6] = q
        details = self.track(row, point)
        error = float(np.max(abs(q-self.end[0,:6])))
        if self.finished and error > .01:
            raise ValueError("motion stopped short of goal")
        stable = (self.finished and error <= .01 and row["moving"] == 0
                  and row["mode"] == 103 and np.max(abs(q-self.previous[0,:6])) < .002)
        self.settled = self.settled+1 if stable else 0
        self.previous, self.last_time = point, received
        self.index += 1
        self.failed = False
        return dict(index=row["index"], q_deg=q.tolist(), mode=row["mode"], moving=row["moving"],
                    started=start, received=received, tcp_mm_deg=row["tcp_mm_deg"], speed=row["speed"],
                    error_deg=error, gripper=row["gripper"], **details)

    def track(self, row, point):
        q = point[0,:6]
        table_mm = np.inf
        for model in self.models:
            model.segment(self.previous, point, "measured motion")
            model.segment(point, self.end, "remaining motion")
            fk = model.forward(model.angles(point))
            table, _ = model.distances(*model.boxes(fk))
            table_mm = min(table_mm, 1000*table.min())
            # The only accepted TCP has zero flange offset.
            expected = np.linalg.solve(fk[0,0], fk[0,6])[:3,3]*1000
            if np.linalg.norm(vector(row["tcp_mm_deg"])[:3]-expected) > .5:
                raise ValueError("actual TCP disagrees with measured DH")
        if (np.max(abs(q[:5]-self.origin[0,:5])) > .003
                or q[5] < self.origin[0,5]-.002 or q[5] > self.end[0,5]+.01
                or q[5] < self.previous[0,5]-.002
                or np.max(abs(q-self.previous[0,:6])) > SPEED*PERIOD+.02):
            raise ValueError("outside trial tracking bounds")
        if self.acknowledged and self.index >= BASELINE+9 and q[5]-self.origin[0,5] < .002:
            raise TimeoutError("no forward J6 progress after acknowledgement")
        return dict(table_mm=float(table_mm))


def begin_window(pair, guard, clock, synchronize=None):
    goal = vector(pair.goal(guard.end[0,:6]))
    if np.max(abs(goal-guard.end[0,:6])) > 1e-9:
        raise ValueError("ROS goal changed")
    if synchronize is None:
        return goal, clock()
    # Phase the first tick relative to an extra, completed SDK transaction.
    # All baseline checks and the 25/50 ms deadlines still apply.
    current = synchronize()
    if (current["bus"] != guard.status["bus"] or current["gripper"] != CLOSED
            or current["moving"] != 0 or current["mode"] != 103
            or current["speed"] != guard.status["speed"]
            or np.max(abs(vector(current["q_deg"])-guard.origin[0,:6])) > .003):
        raise ValueError("initial feedback changed before baseline")
    return goal, clock()+.003


def checked_tick(pair, guard, i, due, clock, sleep, sample_bus):
    commit = i == BASELINE-1
    early_bus = sample_bus is not None and (commit or (i >= BASELINE and guard.prefetch_during_motion))
    if early_bus:
        # Query configuration during the idle tail of the preceding tick. No
        # parallel SDK clients, no reuse of the previous cycle's register values.
        # The observed 5-10 ms transaction must finish close to the tick.
        # An early reply also reduces the remaining 50 ms budget.
        # Centre the pre-send transaction on its observed duration. Starting
        # too early can waste almost an entire SDK poll before the ROS read.
        lead = .008 if commit and guard.prefetch_during_motion else (.010 if commit else .005)
        sleep(max(0., due-lead-clock()))
        sample_bus()
    sleep(max(0., due-clock()))
    row = pair.frame(i, due+PERIOD, target=False)
    result = guard.check(row, due, clock())
    now = clock()
    deadline = due+PERIOD
    if early_bus:
        start, reply = row["bus_requested"], row["bus_received"]
        if not (due-.013 <= start <= reply <= row["started"] and now-start < PERIOD):
            raise TimeoutError(f"stale or mistimed RS485 configuration sample, "
                               f"request-to-check {1000*(now-start):.3f} ms")
        deadline = min(deadline, reply+PERIOD)
        result.update(bus_requested=start, bus_received=reply, bus_age_ms=1000*(now-reply),
                      bus_total_ms=1000*(now-start))
    result["cycle_ms"] = (now-due)*1000
    guard.trace.append(result)
    if now >= deadline:
        raise TimeoutError("late safety check")
    if commit and (result["cycle_ms"] > SEND_BUDGET_MS or deadline-now < .025):
        raise TimeoutError(f"insufficient time for motion acknowledgement: {1000*(deadline-now):.2f} ms")
    return result, deadline


def execute(pair, guard, drive, *, clock=time.monotonic, sleep=time.sleep, synchronize=None,
            sample_bus=None):
    """Authorize once from fresh feedback. An ambiguous send also requires a stop."""
    if guard.failed or guard.attempted or guard.index:
        raise ValueError("session already used")
    rows = guard.trace
    try:
        goal, epoch = begin_window(pair, guard, clock, synchronize)
        for i in range(BASELINE+guard.max_frames):
            due = epoch+i*PERIOD
            result, deadline = checked_tick(pair, guard, i, due, clock, sleep, sample_bus)
            if i == BASELINE-1:
                guard.attempted = True
                submitted = clock()
                drive.submit(goal)
                result["ack_ms"] = (clock()-submitted)*1000
                result["cycle_with_ack_ms"] = (clock()-due)*1000
                if clock() >= deadline:
                    raise TimeoutError("late motion acknowledgement")
                guard.acknowledged = True
            elif guard.settled >= HOLD:
                drive.verify_endpoint()
                return rows
        raise TimeoutError("endpoint never settled")
    except BaseException as exc:
        guard.failed = True
        if guard.attempted:
            try:
                drive.stop_and_verify()
            except BaseException as stop:
                raise RuntimeError(f"{exc}; STOP UNCONFIRMED: {stop}") from stop
        if hasattr(exc, "add_note"):
            exc.add_note(f"checked frames={len(rows)}, submission attempted={guard.attempted}")
        raise
