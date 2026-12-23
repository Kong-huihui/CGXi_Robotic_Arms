"""Cabinet IO adapters. No SDK is loaded in offline or PICO-only modes."""
import ctypes as ct
import json
import time

import numpy as np

from pico_stream import PathAction, PathDownloadData, PathRunMsg, packet
from feedback import Feedback
from pico_guard import AT_TARGET_COUNTS, Guard, require
from read_pose import Vec, capture, check, gripper_bus
from trial import vector
from clearance import ROOT

DATA = ROOT / "c6_ros2" / "validation"


STOPPED = (0, 10001)
# Only the slave configuration is reusable. Position/status registers, path
# ownership and joint feedback still come from this frame. Times in seconds.
BUS_REFRESH = .200
BUS_MAX_AGE = .250


class ReadOnly:
    def __init__(self, stage, sdk, handle, *, path_index=1, grasp=False, manual_recovery=False):
        require(type(path_index) is int and 0 <= path_index <= 9, "invalid path index")
        self.path_index = path_index
        sdk.cr_path_currentRunStatus_get.argtypes = [ct.c_int, ct.POINTER(PathRunMsg)]
        sdk.cr_path_all_index_get.argtypes = [ct.c_int, ct.POINTER(ct.c_int), ct.POINTER(ct.c_int)]
        self.reader = Feedback(sdk, handle)
        self.sdk, self.handle = sdk, handle
        self.record = capture(sdk, handle)
        self.status = self.reader.status()
        self.guard = Guard(stage, self.record, self.status, grasp=grasp, manual_recovery=manual_recovery)
        self.idle(self.guard.actual[0, :6])
        self.pending_bus = None
        self.bus_sample = None
        self.cached_at = None
        self.free_slot()

    def path_status(self):
        msg = PathRunMsg(-1, -1)
        check(self.sdk.cr_path_currentRunStatus_get, self.handle, ct.byref(msg))
        return msg.pathrunstatus, msg.pointIndex

    def free_slot(self):
        require(self.path_status()[0] in STOPPED, "another path is active")
        values = (ct.c_int*51)(*([-2]*51))
        count = ct.c_int(-1)
        check(self.sdk.cr_path_all_index_get, self.handle, values, ct.byref(count))
        require(0 <= count.value <= len(values), "invalid path list length")
        slots = values[:count.value]
        require(all(-1 <= x <= 49 for x in slots) and len(set(slots)) == len(slots),
                "invalid path list")
        require(self.path_index not in slots, "path slot occupied")

    def refresh_bus(self):
        self.bus_sample = None  # never fall back after a failed read
        bus = gripper_bus(self.sdk, self.handle)
        require(bus == self.status["bus"], "gripper bus changed")
        self.bus_sample = (bus, time.monotonic())
        self.cached_at = None

    def can_reuse_bus(self, streaming):
        g = self.guard
        return (streaming and g.jaw_since is None and g.held_at is None and not g.dropped
                and g.command_reg == g.jaw)

    def sample_bus(self, *, shadow_running=False):
        require(self.pending_bus is None, "unconsumed RS485 configuration")
        requested = time.monotonic()
        reuse = (self.can_reuse_bus(getattr(self, "active", False) or shadow_running)
                 and self.bus_sample is not None
                 and 0 <= requested-self.bus_sample[1] < BUS_REFRESH)
        if not reuse:
            self.refresh_bus()
        bus, sampled = self.bus_sample
        # requested/received bound the local check, sampled dates the SDK reply.
        self.pending_bus = dict(bus=bus.copy(), bus_requested=requested,
                                bus_received=time.monotonic(), bus_sampled=sampled,
                                bus_cached=reuse)

    def idle(self, q):
        self.idle_target(q)
        require(self.queue_empty(), "nonempty cabinet queue")

    def queue_empty(self):
        count = ct.c_int(-1)
        check(self.sdk.cr_move_cache_num_get, self.handle, ct.byref(count))
        require(count.value >= 0, "invalid cabinet queue length")
        return count.value == 0

    def idle_target(self, q):
        target = Vec()
        check(self.sdk.cr_get_jointTargetPos, self.handle, target)
        actual = vector(target)
        require(np.max(abs(actual-q)) <= .015, "differing cabinet target")
        return actual

    def read_arm(self):
        row = self.reader.state()
        row["path_status"], row["path_index"] = self.path_status()
        return row

    def read_tool(self):
        pending, self.pending_bus = self.pending_bus, None
        require(pending is not None, "missing fresh RS485 configuration")
        self.cached_at = pending["bus_sampled"] if pending.get("bus_cached") else None
        data = (ct.c_int*4)(-1, -1, -1, -1)
        check(self.sdk.cr_get_int16RegValue, self.handle, 100, 4, data)
        if self.cached_at is not None:
            require(0 <= time.monotonic()-self.cached_at < BUS_MAX_AGE,
                    "expired RS485 configuration")
        return dict(gripper=dict(zip(("0x0202", "0x0200", "0x0201"), data)),
                    jaw_command=data[3], **pending)

    def read(self):
        require(self.pending_bus is not None, "missing fresh RS485 configuration")
        row = self.read_arm()
        row.update(self.read_tool())
        return row


class Cabinet(ReadOnly):
    """Only the explicit on-site mode constructs a write-capable adapter."""
    def __init__(self, stage, sdk, handle, *, path_index=1, grasp=False, manual_recovery=False):
        super().__init__(stage, sdk, handle, path_index=path_index, grasp=grasp, manual_recovery=manual_recovery)
        self.active = False
        self.sdk.cr_path_action.argtypes = [ct.c_int, ct.c_int, ct.c_int]
        self.sdk.cr_path_download.argtypes = [ct.c_int, PathDownloadData]
        self.sdk.cr_set_int16RegValue.argtypes = [ct.c_int, ct.c_uint, ct.c_uint,
                                                  ct.POINTER(ct.c_int)]
        self.sdk.cr_moveControl.argtypes = [ct.c_int, ct.c_int]

    def refresh_bus_for_submit(self, cmd, row):
        """Recheck cached slave settings after planning, before checking frame age."""
        if self.cached_at is None:
            return
        now = time.monotonic()
        if cmd.kind == "jaw" or (cmd.kind == "arm" and now - self.cached_at >= BUS_REFRESH):
            self.refresh_bus()
            row["bus_recheck_ms"] = (time.monotonic() - now) * 1000

    def submit(self, cmd):
        if self.cached_at is not None:
            require(cmd.kind == "arm" and 0 <= time.monotonic()-self.cached_at < BUS_MAX_AGE,
                    "fresh RS485 configuration required")
        self.guard.claim(cmd)
        if cmd.kind == "start":
            require(not self.active, "stream already started")
            self.bus_sample = None
            self.active = True  # a lost seed reply must also initiate stop
            # The supplied ROS 2 controller enters passthrough with action 2
            # before downloading moveType=0 points, although the header calls
            # action 2 "pause". An empty-slot START=1 and a bare download were
            # both accepted by this cabinet without executing motion.
            self.seed_rpc = {"started_unix_ns": time.time_ns()}
            check(self.sdk.cr_path_action, self.handle, self.path_index, PathAction.PAUSE)
            self.seed_rpc["action_ok_unix_ns"] = time.time_ns()
            check(self.sdk.cr_path_download, self.handle,
                  packet(self.path_index, cmd.joints, self.guard.tcp(cmd.point(self.guard.curve))))
            self.seed_rpc["download_ok_unix_ns"] = time.time_ns()
        elif cmd.kind == "arm" and self.active:
            check(self.sdk.cr_path_download, self.handle,
                  packet(self.path_index, cmd.joints, self.guard.tcp(cmd.point(self.guard.curve))))
        elif cmd.kind == "jaw" and self.active:
            self.bus_sample = None
            self.guard.curve.mm(cmd.jaw)
            check(self.sdk.cr_set_int16RegValue, self.handle, 103, 1, (ct.c_int*1)(cmd.jaw))
        else:
            raise ValueError("stream not active or invalid operation")

    def stop(self):
        require(self.active, "stream not active")
        self.active = False
        self.bus_sample = None
        try:
            check(self.sdk.cr_path_action, self.handle, self.path_index, PathAction.STOP)
        except BaseException:
            # Independent deceleration request, never retry the path action.
            check(self.sdk.cr_moveControl, self.handle, 0)
            raise

    def verify_halt(self, *, after_drop=False, sample_period=None):
        # Run on exit only. This independent readback cannot prove an external stop.
        previous = None
        stable = 0
        samples = 0
        last_reset = "no feedback samples"
        deadline = time.monotonic()+1.5
        while time.monotonic() < deadline:
            if sample_period is not None:
                due = time.monotonic() + sample_period
            self.pending_bus = None
            self.sample_bus()
            row = self.read()
            q, g = vector(row["q_deg"]), row["gripper"]
            held = self.guard.held_at
            at_target = (g["0x0201"] == 1 and
                         abs(g["0x0202"]-row["jaw_command"]) <= AT_TARGET_COUNTS and
                         (held is None or self.guard.opening))
            holding = (self.guard.grasp and g["0x0201"] == 2 and
                       row["jaw_command"] <= g["0x0202"] and
                       (held is not None or
                        (self.guard.jaw_since is not None and not self.guard.opening)))
            # A latched drop remains a follow fault even at the commanded
            # position. Only the post-fault stop audit may accept this state.
            dropped_at_target = (after_drop and self.guard.grasp and g["0x0201"] == 3
                                 and g["0x0202"] == row["jaw_command"])
            # Keep the last reset reason even if subsequent samples were stable.
            samples += 1
            dq = None if previous is None else max(abs(q-previous))
            checks = dict(path=row["path_status"] in STOPPED, motion=not row["moving"],
                          mode=row["mode"] == 103, joints=dq is not None and dq <= .002,
                          bus=row["bus"] == self.status["bus"], ready=g["0x0200"] == 1,
                          grip=at_target or holding or dropped_at_target,
                          range=0 <= g["0x0202"] <= 1000 and 0 <= row["jaw_command"] <= 1000,
                          command=row["jaw_command"] == self.guard.command_reg)
            if all(checks.values()):
                stable += 1
                if stable >= 5:
                    self.idle(q)
                    return
            else:
                stable = 0
                failed = ",".join(key for key, ok in checks.items() if not ok)
                step = "first" if dq is None else f"{dq:.6f}"
                last_reset = (f"#{samples} {failed}, mode={row['mode']}, moving={row['moving']}, "
                              f"path={row['path_status']}, dq_deg={step}, grip_state={g['0x0201']}, "
                              f"jaw={g['0x0202']}/{row['jaw_command']}/{self.guard.command_reg}")
            previous = q
            # A completed RUA primitive samples start-to-start, including SDK
            # time. Fault paths and other callers retain the full post-read wait.
            time.sleep(.05 if sample_period is None else max(0., due - time.monotonic()))
        raise TimeoutError("arm or gripper feedback did not settle "
                           f"(samples={samples}, stable={stable}/5, last reset={last_reset})")


class Mock:
    """No SDK. One packet per ACK, measured state supplied only on next read."""
    path_index = 1

    def __init__(self, stage, ack_ms=0.):
        self.record = json.loads((DATA/"third_readback.json").read_text())
        self.status = self.record["status"]
        self.guard = Guard(stage, self.record, self.status)
        self.q = self.guard.actual[0, :6].copy()
        self.jaw = self.command = self.guard.jaw
        self.active = False
        self.sent = []
        self.stops = self.jaw_ticks = 0
        self.ack_ms = ack_ms

    def submit(self, cmd):
        self.guard.claim(cmd)
        self.simulate(cmd)

    def simulate(self, cmd):
        """Apply an offline event to the mock encoders only."""
        if cmd.kind == "start":
            self.free_slot()
            self.active = True
        else:
            require(self.active, "inactive mock path")
            if cmd.kind == "arm":
                data = packet(self.path_index, cmd.joints,
                              self.guard.tcp(cmd.point(self.guard.curve)))
                self.q = np.array(data.pathData.pathPoints[0].jointpos[:])
            else:
                require(cmd.kind == "jaw" and not self.jaw_ticks, "unexpected jaw write")
                self.jaw_ticks = 2
                self.command = cmd.jaw
        self.sent.append(cmd)
        if self.ack_ms:
            time.sleep(self.ack_ms*.001)

    def stop(self):
        self.stops += 1
        self.active = False
        if self.ack_ms:
            time.sleep(self.ack_ms*.001)

    def verify_halt(self):
        self.free_slot()
        for _ in range(2):
            self.read()
        require(self.jaw == self.command, "jaw still moving")

    def free_slot(self):
        require(not self.active, "another path is active")

    def queue_empty(self):
        return not self.active

    def idle(self, q):
        require(not self.active, "another path is active")
        require(np.max(abs(q-self.q)) <= .015, "mock target mismatch")

    def read(self):
        if self.jaw_ticks:
            self.jaw_ticks -= 1
            if not self.jaw_ticks:
                self.jaw = self.command
        pt = np.array([[*self.q, self.guard.curve.mm(self.jaw)/1000]])
        return dict(q_deg=self.q.tolist(), tcp_mm_deg=self.guard.tcp(pt).tolist(),
                    mode=109 if self.active else 103, moving=int(self.active),
                    path_status=int(self.active), path_index=self.path_index,
                    speed=self.status["speed"], bus=self.status["bus"], jaw_command=self.command,
                    gripper={"0x0200": 1, "0x0201": int(not self.jaw_ticks), "0x0202": self.jaw})
