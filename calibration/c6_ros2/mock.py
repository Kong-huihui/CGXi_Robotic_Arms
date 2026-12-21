"""Isolated endpoint test using a historical right-arm fixture and ideal joint interpolation."""
import json

import numpy as np

from clearance import ROOT
from trial import CLOSED, prepare


def fixture():
    record = json.loads((ROOT/"inspection/20261213_143903_814928.json").read_text())
    limits = [[180., -v, v] for v in (360., 360., 165., 360., 360., 360.)]
    status = dict(model="C6", cabinet=0, mode=103, moving=0, speed=15, lua=1, queue=0,
                  bus=dict(port=1, slave=1, scan_ms=100, operate=0, auto_connect=0), limits=[limits]*2)
    return record, status


class Mock:
    def __init__(self, stage):
        self.record, self.status = fixture()
        self.guard, self.summary = prepare(stage, self.record, self.status, live=False)
        self.goal = None
        self.stops = self.steps = 0

    def submit(self, goal):
        if self.goal is not None:
            raise ValueError("second submission")
        self.goal = goal.copy()

    def stop_and_verify(self):
        self.stops += 1

    def verify_endpoint(self):
        if self.steps < 240 or not np.allclose(self.goal, self.guard.previous[0,:6], rtol=0, atol=.01):
            raise ValueError("endpoint not reached")

    def read(self):
        q = self.guard.origin[0,:6].copy()
        if self.goal is not None:
            # 12 substeps per virtual 50 ms. This is not a model of cabinet timing.
            self.steps += 12
            t = min(1., self.steps/240)
            q += (self.goal-q)*(3*t*t-2*t*t*t)
        moving = 0 < self.steps < 240
        # Rotating only J6 leaves the flange origin fixed.
        return dict(q_deg=q.tolist(), tcp_mm_deg=self.record["flange_mm_deg"], gripper=CLOSED.copy(),
                    speed=15, mode=100 if moving else 103, moving=int(moving), bus=self.status["bus"])


class MockLift(Mock):
    """Offline 30 mm line using the recorded IK points, one point per tick."""
    def __init__(self, stage, *, stop=0):
        from lift import DATA, STARTS, prepare_lift
        path = STARTS[stop][3]
        self.record = json.loads((DATA/path).read_text())
        self.status = self.record["status"]
        self.guard, self.summary = prepare_lift(stage, self.record, self.status, stop=stop)
        self.goal = None
        self.stops = self.steps = 0

    def read(self):
        from lift import N
        if self.goal is not None:
            self.steps += 1
        i = min(N,self.steps)
        moving = 0 < i < N
        tcp = self.guard.start_tcp + (self.guard.target_tcp-self.guard.start_tcp)*(i/N)
        return dict(q_deg=self.guard.points[i,0,:6].tolist(), tcp_mm_deg=tcp.tolist(),
                    gripper=CLOSED.copy(), speed=15, mode=100 if moving else 103,
                    moving=int(moving), bus=self.status["bus"])

    def verify_endpoint(self):
        if not np.allclose(self.goal, self.guard.previous[0,:6], rtol=0, atol=.01):
            raise ValueError("lift endpoint not reached")
