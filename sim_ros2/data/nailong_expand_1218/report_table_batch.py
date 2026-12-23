"""Match headless PhysX reports to the exact trajectory bytes and build local inspection files."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PREVIEW = ROOT / "preview"
OUT = PREVIEW / "pick_200"


def load_results(dirs):
    reports = {}
    for directory in dirs:
        for path in directory.glob("[0-9]*.json"):
            result = json.loads(path.read_bytes())
            result = result.get("check",result)
            if "plan_sha256" in result:
                reports[result["plan_sha256"]] = result
    return reports


def summarize(dirs):
    poses = json.loads((PREVIEW / "beam_camera_200/poses.json").read_bytes())["poses"]
    reports = load_results(dirs)
    rows, detail, traces = [], [], []
    assert len(poses) == 200
    for i, pose in enumerate(poses, 1):
        file = OUT / f"{i:02}.json"
        raw = file.read_bytes()
        plan = json.loads(raw)
        assert i == pose["id"] and plan["scene"] == pose["usd"]
        assert plan["simulation_only"] and plan["control_hz"] == 20 and plan["physics_hz"] == 240
        points = plan["points"]
        assert all(p["issue_ms"] == k*50 and len(p["joints_deg"]) == 6
                   for k,p in enumerate(points, 1))
        check = reports.get(hashlib.sha256(raw).hexdigest())
        if check is None:
            raise ValueError(f"Missing PhysX report or modified plan {file}")
        assert i == check["id"] and check["steps"] == len(points)*12
        assert check["passed"] == all(check["checks"].values())
        detail.append(check)
        row = {key:pose[key] for key in ("id","usd","face","head","edge_deg","x_mm","y_mm")}
        row.update(plan=file.name, points=len(points), seconds=len(points)/20, pitch_deg=plan["pitch_deg"])
        for k in ("pick","release"):
            row.update({k+"_"+a+"_mm": round(v,3) for a,v in zip("xyz",plan[k+"_mm"])})
        row.update(grip_gap_mm=round(plan["grip_gap_mm"],5),
                   min_table_mm=round(plan["min_table_mm"],3),
                   peak_deg_s=round(max(plan["peak_deg_s"]),3),
                   ik_error_mm=round(plan["max_ik_error_mm"],6),
                   passed=check["passed"],
                   failed=" ".join(k for k,v in check["checks"].items() if not v))
        for k in ("probe_mm","carry_min_mm","carry_max_deg","final_error_mm",
                  "final_rotation_deg","rest_residual_mm"):
            row[k] = round(check[k],4)
        rows.append(row)
        # Include a decimated trace for plotting. The JSON remains authoritative.
        trace = []
        for j,p in enumerate(points):
            if j % 5 == 0 or j == len(points)-1 or p["phase"] != points[j+1]["phase"]:
                trace.append([j+1,p["phase"],*(round(x,2) for x in
                             (*p["tip_world_mm"],p["gap_mm"],*p["joints_deg"]))])
        traces.append([row,trace])
    with (OUT/"index.csv").open("w",newline="",encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (OUT/"checks.json").write_text(json.dumps(detail,indent=2,allow_nan=False)+"\n")
    html = (ROOT/"../../table_paths.html").read_text().replace("100 个场景","200 个场景")
    (OUT/"paths.html").write_text(html.replace("/*TRAJECTORIES*/[]",json.dumps(
        traces,separators=(",",":"),allow_nan=False)))
    print("Passed",sum(r["passed"] for r in rows),"/",len(rows))
    for r in rows:
        if not r["passed"]:
            print(r["id"],r["failed"],r["final_error_mm"],r["rest_residual_mm"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports",type=Path,nargs="+")
    summarize(parser.parse_args().reports)
