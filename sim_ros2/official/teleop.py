"""PICO simulation input with a user-selected official IK backend."""
import os
from pathlib import Path
import numpy as np
from scipy.spatial.transform import Rotation

from pico_settings import Settings
from sim_ros2.pico_motion import BASIS, Motion, relative
from sim_ros2.official.adapter import Planner, PERIOD
from sim_ros2.official.evaluation import bounds


class Teleop(Motion):
    def __init__(self, ctrl, q, offset, name, out):
        super().__init__(ctrl.guard, ctrl.limits, q, offset)
        self.ctrl = ctrl
        self.settings = Settings.load(Path(__file__).resolve().parents[2] /
                                      '.isaacsim-local/pico-c6/panel-settings.json')
        self.axes = None
        if self.settings.table_aligned:
            f, r = np.radians(self.settings.table_axes_deg)
            self.axes = np.linalg.solve([[np.cos(r),np.sin(f),0.],
                                         [-np.sin(r),np.cos(f),0.],[0.,0.,1.]], BASIS)
        low, high, rates = bounds()
        self.name = name
        self.worker = Planner(name, self, np.maximum(ctrl.limits[0,:,0], low),
                              np.minimum(ctrl.limits[0,:,1], high),
                              np.minimum(ctrl.speed[0],rates), out/(name+'.log'),
                              combined=os.getenv('PICO_SIM_COMBINED') == '1')
        print('SIM_PLANNER', name, self.settings.translation, self.settings.rotation, flush=True)

    def release(self, i):
        super().release(i)
        self.worker.reset = True
        self.worker.last_q = None

    def plan(self, i, pose, previous, speed, dt):
        if i != 0 or dt != PERIOD:
            raise ValueError('Expected right arm at 20 Hz')
        ref, origin, attitude, basis = self.anchors[i]
        shift, turn = relative(ref, pose, basis)
        if self.axes is not None:
            shift = self.axes @ np.subtract(pose[:3],ref[:3])
        position = origin + self.settings.translation*.01*shift
        rotation = Rotation.from_rotvec(self.settings.rotation*.01*turn.as_rotvec())*attitude
        self.display_target = position, rotation
        pickup = self.stationary_pickup(i, pose)
        if pickup is not None:
            self.display_target = origin, attitude
            return pickup.copy(), pickup.copy()
        q = self.worker.plan(self.ctrl.actual[0], (position, rotation), previous)
        return q, q
