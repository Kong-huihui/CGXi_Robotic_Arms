"""Acceptance checks and trace for the 20% AG-105 plush handoff."""
from pathlib import Path

import numpy as np

from plush import REGIONS

OUTPUT = Path(__file__).resolve().parent / ".isaacsim-local/check/plush_handoff.csv"


class PlushTrace:
    def __init__(self, pick):
        self.pick = pick
        self.rows = []

    def record(self, dt):
        obj, centers, gap = self.pick.observation()
        force = np.linalg.norm(self.pick.impulses, axis=2) / dt
        self.rows.append([self.pick.time, *(obj[:3]*1000), *(gap*1000),
                          *(self.pick.compression()*1000), *force.ravel(),
                          *((obj[2]-centers[:, 2])*1000)])

    def verify(self, widths, destination):
        data = np.asarray(self.rows)
        assert len(data) == self.pick.ctrl.physics_steps and np.isfinite(data).all()
        header = ("time_s,x_mm,y_mm,z_mm,left_gap_mm,right_gap_mm,"
                  "head_minus_mm,head_plus_mm,belly_minus_mm,belly_plus_mm,"
                  "left_jaw1_N,left_jaw2_N,right_jaw1_N,right_jaw2_N,"
                  "relative_z_left_mm,relative_z_right_mm")
        np.savetxt(OUTPUT, data, header=header, delimiter=",", comments="", fmt="%.6f")
        time = data[:, 0]
        assert np.allclose(np.diff(time), self.pick.ctrl.physics_dt)
        assert np.max(abs(data[time < 8., 6:10])) < .1
        # Independent carry windows; the two grippers never share the load here.
        for i, (name, start, end, release) in enumerate((
                ("Head", 10., 14.4, 15.75), ("Belly", 17.8, 22.4, 22.90))):
            solo = (time >= start) & (time < end)
            sides = data[:, 6+2*i:8+2*i]
            compression = sides.sum(axis=1)
            settled = np.median(compression[solo])
            forces = data[solo, 10+2*i:12+2*i]
            gap = np.median(data[solo, 4+i])
            drift = np.ptp(data[solo, 14+i])
            released = (time > release) & (compression < .05*settled)
            assert released.any(), f"{name} did not recover after release"
            recovery = time[np.flatnonzero(released)[0]] - release
            print("PLUSH", name, "compression_mm", round(settled, 3),
                  "opening_mm", round(gap, 3), "force_N", np.median(forces, axis=0).round(3),
                  "relative_z_range_mm", round(drift, 3), "release_to_95pct_s", round(recovery, 4),
                  "peak_side_mm", sides.max(axis=0).round(3), flush=True)
            width_mm = widths[i]*1000
            assert .12*width_mm < settled < .25*width_mm
            assert abs(width_mm - gap - settled) < 1.
            assert np.max(sides) < REGIONS[name][3]*1000 - .25
            assert drift < 1. and np.all(forces > .1)
            nominal = self.pick.ctrl.arms[i].force_per_jaw
            assert np.allclose(np.median(forces, axis=0), nominal, rtol=.10)
            assert recovery < .65 and np.max(abs(sides[time > release+.65])) < .1
        error = np.linalg.norm(data[-1, 1:4]-1000*np.array(destination))
        assert error < 3.
        print("PLUSH_VERIFIED", "placement_error_mm", round(error, 3), OUTPUT, flush=True)
