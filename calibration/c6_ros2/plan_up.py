"""Read-only IK plan from the current C6 fingertip pose."""
import json
import os
from pathlib import Path

import numpy as np
from pxr import Usd

from clearance import SCENE
from pico_device import ReadOnly
from read_pose import connection


def main():
    stage = Usd.Stage.Open(str(SCENE))
    with connection() as (sdk, handle):
        device = ReadOnly(stage, sdk, handle)
        guard = device.guard
        device.sample_bus()
        guard.feedback(device.read(), running=False)
        initial = guard.actual.copy()
        start, orientation, _ = guard.motion.tool(0, initial[0, :6])
        previous = initial.copy()
        path = [initial[0, :6].tolist()]
        for index in range(1, 61):
            target = start + np.array([0., 0., .0005 * index])
            joints = guard.motion.solve(0, previous[0, :6], target, orientation)
            point = previous.copy()
            point[0, :6] = joints
            previous = point
            path.append(joints.tolist())
        actual_end, end_rotation, _ = guard.motion.tool(0, previous[0, :6])
        result = dict(start_q_deg=path[0], goal_q_deg=path[-1],
                      start_tip_mm=(start*1000).tolist(),
                      goal_tip_mm=(actual_end*1000).tolist(),
                      tip_displacement_mm=((actual_end-start)*1000).tolist(),
                      orientation_error_deg=float(np.degrees(
                          (end_rotation*orientation.inv()).magnitude())),
                      jaw_register=guard.jaw, planned_segments=60, points_q_deg=path)
        folder = Path(os.environ["PICO_C6_OUTPUT"])
        (folder/"plan_up30.json").write_text(json.dumps(result, indent=2))
        print("PICO_C6_UP30_PLAN", json.dumps({k: v for k, v in result.items()
                                               if k != "points_q_deg"}), flush=True)


if __name__ == "__main__":
    main()
