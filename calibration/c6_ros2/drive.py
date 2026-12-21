"""Private one-point binding to the bundled C6 SDK. No enable, retry, or reset."""
import ctypes as ct
import time

import numpy as np

from read_pose import Vec, check
from trial import ACC, BASELINE, CLOSED, SPEED, START, STEP, vector


class Point(ct.Structure):
    _fields_ = [
        ("pose", Vec), ("jointpos", Vec), ("tcpOffset", Vec), ("tcpID", ct.c_int),
        ("coordinateType", ct.c_int), ("coordinatePose", Vec), ("speed", Vec),
        ("acc", Vec), ("jerk", Vec), ("pointTransType", ct.c_int),
        ("pointTransRadius", ct.c_double), ("poseTranType", ct.c_int),
        ("motiontriggerMode", ct.c_int)]


class Drive:
    def __init__(self, reader, guard):
        self.reader, self.guard = reader, guard
        self.requested = False
        self.end_readback = None
        self.stop_confirmed = False

    def submit(self, goal):
        g = self.guard
        goal = vector(goal)
        if (self.requested or g.failed or not g.attempted or g.index != BASELINE
                or np.max(abs(g.previous[0,:6]-START)) > .015
                or np.max(abs(goal-g.end[0,:6])) > 1e-9
                or np.max(abs(goal-g.origin[0,:6]-[0,0,0,0,0,STEP])) > 1e-9):
            raise ValueError("unverified or repeated trial")
        p = Point()
        p.jointpos[:] = goal
        p.tcpID = -1
        p.coordinateType = 1  # jointCoordinate
        p.speed[:] = [SPEED]*6
        p.acc[:] = [ACC]*6
        p.jerk[:] = [60.]*6
        p.motiontriggerMode = 1  # MovetriggerbyOnlyRpc. Zero blend, stop at point.
        send = self.reader.sdk.cr_move_joint
        send.argtypes = [ct.c_int, Point, ct.c_int]
        self.requested = True
        check(send, self.reader.handle, p, 0)  # nonblocking, keep polling actual state

    def verify_endpoint(self):
        start = time.monotonic()
        final = self.reader.read()
        if (time.monotonic()-start >= .05 or final["mode"] != 103 or final["moving"]
                or final["gripper"] != CLOSED or final["speed"] != self.guard.status["speed"]
                or max(np.max(abs(vector(final[key])-self.guard.end[0,:6]))
                       for key in ("target_deg", "q_deg")) > .01):
            raise ValueError("endpoint verification failed following settling")
        self.end_readback = final

    def stop_and_verify(self):
        if not self.requested:
            return
        # Best effort only. A network failure can prevent delivery.
        check(self.reader.sdk.cr_moveControl, self.reader.handle, 0)  # DecStop
        until = time.monotonic()+1.
        previous, still = None, 0
        while time.monotonic() < until:
            row = self.reader.state()
            q = vector(row["q_deg"])
            if (not row["moving"] and row["mode"] == 103 and previous is not None
                    and np.max(abs(q-previous)) <= .002):
                still += 1
                if still == 3:
                    self.stop_confirmed = True
                    return
            else:
                still = 0
            previous = q
            time.sleep(.04)
        raise TimeoutError("stop not confirmed by cabinet and joints")
