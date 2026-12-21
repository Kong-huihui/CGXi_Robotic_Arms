"""Common planner inputs, timing, and scoring in the calibrated world frame."""
import json
from pathlib import Path
import time

import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from pico_guard import Guard
from pico_settings import Settings
from sim_ros2.official.adapter import Planner, PERIOD

HERE = Path(__file__).resolve().parent
SOLVERS = ('current', 'placo', 'servo', 'rmpflow')


def position_lag(samples):
    """Least-squares shift of the target at a uniform 20 Hz, first point held."""
    target = np.asarray([s['target_mm'] for s in samples])
    actual = np.asarray([s['tip_mm'] for s in samples])
    if len(samples) < 2 or np.ptp(target, axis=0).max() < 1e-6:
        return {}
    # For each integer shift, solve the fractional frame by linear projection.
    indices = np.arange(len(samples))
    candidates = []
    for k in range(min(6, len(samples)-1)):
        a = target[np.maximum(0, indices-k)]
        delta = target[np.maximum(0, indices-k-1)] - a
        denom = np.sum(delta**2)
        f = np.clip(np.sum((actual-a)*delta)/denom, 0., 1.) if denom else 0.
        rms = np.sqrt(np.mean(np.sum((a + f*delta-actual)**2, axis=1)))
        candidates.append((float(rms), float((k+f)*PERIOD*1000)))
    error, lag = min(candidates)
    return dict(lag_ms=lag, aligned_rms_mm=error)


def bounds():
    ref = HERE.parents[1] / 'calibration/c6_ros2/validation/third_readback.json'
    data = np.asarray(json.loads(ref.read_text())['status']['limits'])
    return data[:,:,1].max(0), data[:,:,2].min(0), data[:,:,0].min(0)


def excerpt(motion, q):
    """Move the recorded 6D gesture to a common start, preserving displacements."""
    clip = json.loads((HERE.parent/'ik_sample.json').read_text())
    rows = np.array(clip['samples'])
    p, r, _ = motion.tool(0, q)
    rotate = Slerp(rows[:,0], Rotation.from_quat(rows[:,4:]))
    ts = np.minimum(np.arange(int(np.ceil(rows[-1,0]/PERIOD))+1)*PERIOD, rows[-1,0])
    pos = np.column_stack([np.interp(ts, rows[:,0], x) for x in rows[:,1:4].T])
    targets = list(zip(pos-pos[0]+p, rotate(ts)*rotate(0.).inv()*r))
    return targets + [targets[-1]]*20


class Trial:
    """Use the actual PICO interpolator for the reference arm."""
    arm_step = Guard.arm_step
    _interpolate = Guard._interpolate
    settings = Settings(100, 100, 20)

    def __init__(self, name, motion, out):
        self.motion = motion
        self.name = name
        self.samples = []
        low, high, self.joint_rate = bounds()
        self.low = np.maximum(motion.limits[0,:,0], low)
        self.high = np.minimum(motion.limits[0,:,1], high)
        self.worker = None if name == 'current' else Planner(
            name, motion, self.low, self.high, self.joint_rate, out/(name+'.log'))

    def step(self, q, previous, target):
        start = time.perf_counter()
        if self.worker:
            result = self.worker.plan(q, target, previous)
        else:
            self.last_goal, self.actual = previous[None], q[None]
            result = self.arm_step(*target)
            if result is None:
                raise ValueError('No feasible reference step')
        ms = (time.perf_counter()-start)*1000
        if not (np.all(result >= self.low) and np.all(result <= self.high)):
            raise ValueError('Joint travel exceeded')
        p, r = self.motion.tool(0, q)[:2]
        timings = self.worker.timings if self.worker else {}
        self.samples.append(dict(index=len(self.samples), command_deg=result.tolist(), **timings,
                                 actual_deg=q.tolist(), tip_mm=(p*1000).tolist(),
                                 target_mm=(target[0]*1000).tolist(), solver_ms=ms,
                                 error_mm=float(1000*np.linalg.norm(p-target[0])),
                                 error_deg=float(np.degrees((target[1]*r.inv()).magnitude()))))
        return result

    def close(self):
        if self.worker:
            self.worker.close()

    def metrics(self):
        if not self.samples:
            return dict(points=0)
        err = np.array([s['error_mm'] for s in self.samples])
        angles = np.array([s['error_deg'] for s in self.samples])
        q = np.array([self.samples[0]['actual_deg']]+[s['command_deg'] for s in self.samples])
        speed = np.diff(q,axis=0)/PERIOD
        accel = np.diff(speed,axis=0)/PERIOD
        timings = {k.replace('_ms', '_p95_ms'): float(np.percentile([s[k] for s in self.samples],95))
                   for k in ('scene_ms', 'twist_to_command_ms') if k in self.samples[0]}
        return dict(points=len(err), rms_mm=float(np.sqrt(np.mean(err**2))), **timings,
                    **position_lag(self.samples),
                    rms_deg=float(np.sqrt(np.mean(angles**2))), end_mm=float(err[-1]),
                    peak_speed_deg_s=float(np.max(abs(speed))),
                    peak_accel_deg_s2=float(np.max(abs(accel), initial=0.)),
                    solver_p95_ms=float(np.percentile([s['solver_ms'] for s in self.samples],95)))
