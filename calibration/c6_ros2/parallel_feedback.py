"""Paired ROS feedback. Only the parent may own a command-capable adapter."""
import json
import multiprocessing as mp
import time
from contextlib import contextmanager
from uuid import uuid4

import rclpy
from pxr import Usd
from std_srvs.srv import SetBool

from clearance import SCENE
from link import Pair
from pico_device import BUS_MAX_AGE, ReadOnly, STOPPED
from pico_guard import require
from read_pose import connection


def snapshot(device):
    device.sample_bus()
    row = device.read()
    row["received"] = time.monotonic()
    require(row["path_status"] in STOPPED and device.guard.feedback(row, running=False),
            "not stationary during connection check")
    device.idle(device.guard.actual[0, :6])
    device.free_slot()
    return row


def _tool_process(service, pipe, path_index, grasp, manual_recovery):
    """An isolated SDK connection, never a Cabinet or a second writer."""
    rclpy.init(args=[])
    node = rclpy.create_node("c6_tool_feedback")
    try:
        with connection() as link:
            tool = ReadOnly(Usd.Stage.Open(str(SCENE)), *link, path_index=path_index, grasp=grasp,
                            manual_recovery=manual_recovery)
            initial = snapshot(tool)
            seq = 0

            def sample(request, response):
                nonlocal seq
                started = time.monotonic()
                # The parent owns the live jaw state. It grants cache use per frame.
                tool.sample_bus(shadow_running=request.data)
                reply = tool.read_tool()
                reply.update(seq=seq, tool_start=started, tool_end=time.monotonic())
                response.message = json.dumps(reply, allow_nan=False)
                response.success = True
                seq += 1
                return response

            node.create_service(SetBool, service, sample)
            pipe.send((initial, tool.status))
            while not pipe.poll():
                rclpy.spin_once(node, timeout_sec=.1)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
        pipe.close()


def merge(row, reply, expected, start, now):
    require(type(reply["seq"]) is int and reply["seq"] == expected and
            start <= reply["tool_start"] <= reply["bus_requested"] <=
            reply["bus_received"] <= reply["tool_end"] <= now,
            "unmatched tool reply")
    require(0 <= now-reply["bus_sampled"] < BUS_MAX_AGE, "expired tool configuration")
    require(row.keys().isdisjoint(reply), "duplicate feedback field")
    row.update(reply)


class ParallelPair(Pair):
    """Single outstanding arm/tool pair. Never retry, reuse a reply or switch on failure."""
    def __init__(self, device):
        super().__init__(device.read_arm if device is not None else None)
        self.device = device
        self.seq = 0
        self.process = None
        self.failed = False

    def ready(self):
        super().ready()
        d = self.device
        primary = snapshot(d)
        service = self._start_tool(d.path_index, d.guard.grasp, d.guard.manual_recovery)
        self._match_tool(service, primary)

    @classmethod
    @contextmanager
    def open_readonly(cls, stage, link):
        """ACT startup only. Initialize the two independent readers concurrently."""
        pair = cls(None)
        try:
            service = pair._start_tool(1, False, False)
            d = pair.device = ReadOnly(stage, *link)
            pair.read = d.read_arm
            snapshot(d)
            Pair.ready(pair)
            pair._match_tool(service, snapshot(d))
            yield pair
        finally:
            pair.close()

    def _start_tool(self, path_index, grasp, manual_recovery):
        require(self.process is None, "second worker start")
        service = "/cgxi/tool_" + uuid4().hex + "/read"
        ctx = mp.get_context("spawn")
        self.pipe, child = ctx.Pipe()
        self.process = ctx.Process(target=_tool_process,
                                   args=(service, child, path_index, grasp, manual_recovery))
        try:
            self.process.start()
        finally:
            child.close()
        return service

    def _match_tool(self, service, primary):
        d = self.device
        require(self.pipe.poll(12), "tool startup timed out")
        secondary, status = self.pipe.recv()
        require(status == d.status and secondary["path_status"] in STOPPED
                and secondary["jaw_command"] == primary["jaw_command"]
                and secondary["gripper"] == primary["gripper"]
                and d.guard.feedback(secondary, running=False), "inconsistent connections")
        self.tool = self.pc.create_client(SetBool, service)
        require(self.tool.wait_for_service(timeout_sec=4.), "tool service unavailable")
        snapshot(d)

    def frame(self, index, deadline, *, target=False, streaming=False, serial=False):
        require(not target and not self.failed and self.process.is_alive(),
                "parallel feedback unavailable")
        self.failed = True
        d = self.device
        start = time.monotonic()
        deadline = min(deadline, start+.100) if deadline is not None else start+.100
        require(start < deadline, "feedback deadline passed")
        if serial:
            # Only for the stationary A/B measurement, never a failure fallback.
            require(type(d) is ReadOnly, "read-only comparison required")
            d.sample_bus(shadow_running=streaming)
            self.read = d.read
            row = super().frame(index, deadline, target=False)
        else:
            self.read = d.read_arm
            allow = d.bus_sample is not None and d.can_reuse_bus(streaming)
            future = self.tool.call_async(SetBool.Request(data=allow))
            row = super().frame(index, deadline, target=False)
            self._wait(future.done, deadline)
            result = future.result()
            now = time.monotonic()
            require(now < deadline and self.process.is_alive() and result.success,
                    "late or failed tool reply")
            reply = json.loads(result.message)
            merge(row, reply, self.seq, start, now)
            require(start <= row["started"] <= row["received"] <= now
                    and row["bus"] == d.status["bus"], "unexpected feedback or bus")
            if row["bus_cached"]:
                require(allow and row["bus_sampled"] <= row["bus_requested"],
                        "unexpected cached bus")
            else:
                require(row["bus_requested"] <= row["bus_sampled"] <= row["bus_received"],
                        "missing fresh configuration")
            d.cached_at = row["bus_sampled"] if row["bus_cached"] else None
            d.bus_sample = (row["bus"].copy(), row["bus_sampled"])
            row["arm_started"], row["arm_received"] = row["started"], row["received"]
            overlap = min(row["received"], row["tool_end"])-max(row["started"], row["tool_start"])
            row["overlap_ms"] = max(0., 1000*overlap)
            row["started"] = min(row["started"], row["tool_start"])
            row["received"] = max(row["received"], row["tool_end"])
            self.seq += 1
        self.failed = False
        return row

    def close(self):
        try:
            if self.process is not None:
                self.pipe.close()
                if self.process.pid is not None:
                    self.process.join(3)
                    if self.process.is_alive():
                        self.process.terminate()
                        self.process.join(2)
                    require(self.process.exitcode == 0, "tool feedback process failed")
        finally:
            super().close()
