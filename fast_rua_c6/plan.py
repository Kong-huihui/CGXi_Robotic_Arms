"""Adapt the project's C6 IK planner to estimated poses, never reading evaluation USDs."""
import json
from pathlib import Path
import sys

import numpy as np
from scipy.spatial.transform import Rotation
from g6_clearance import ClearanceError
from sim_ros2.plan_table_batch import Planner


class EstimatedPlanner(Planner):
    def scene(self, row):
        x, y, angle = row["pose"]
        yaw = Rotation.from_euler("z", angle, degrees=True)
        body = np.eye(4)
        body[:3,:3] = Rotation.from_euler(
            "ZYX", [angle+(180 if row["head"]=="right" else 0), 0,
                    180 if row["face"]=="down" else 0], degrees=True).as_matrix()
        body[:3,3] = np.array([x,y,847.])/1000
        return body, np.array([*row["goal"],800.])/1000, yaw


def main():
    planner = EstimatedPlanner()
    for dest in map(Path, sys.argv[1:]):
        targets = json.loads((dest/"targets.json").read_text())
        plans = []
        for idx, target in enumerate(targets, 1):
            if "error" in target:
                plans.append(target)
                continue
            # Common recipes from sim_ros2/pick_settings.json, independent of scene id.
            if target["head"] == "right":
                recipe = (30.,30.,11.)
            elif target["face"] == "up":
                recipe = (24.,14.,11.)
            else:
                recipe = (24.,45.,-1.5)
            row = dict(target,id=idx,usd=f"new{idx}.usda",edge_deg=target["pose"][2])
            try:
                plan = planner.solve(row, *recipe, 58.86460712480545)
                print(dest.name, idx, plan["pick_mm"], plan["release_mm"], len(plan["points"]), flush=True)
            except (ClearanceError, ValueError, np.linalg.LinAlgError) as exc:
                print("No path", dest.name, idx, str(exc), flush=True)
                plan = dict(error=str(exc))
            plans.append(plan)
        (dest/"plans.json").write_text(json.dumps(plans))


if __name__=="__main__":
    main()
