"""Offline evaluation only. Never called from the decision loop."""
import json
from pathlib import Path
import sys

import numpy as np

from simulator import longest
from closed import PARK, REVIEW


def metrics(t, start, goal, events, unexpected):
    xy = start + t[-1,:2]
    height = t[:,2]
    contact = (height>=15) & (t[:,5]>0) & (t[:,4]==0)
    held = longest(contact) >= 5
    released = bool(t[-1,4] and not t[-1,6])
    centered = bool((np.abs(xy-goal)<[77.5,95]).all())
    checks = []
    last = 0
    for event in events["decisions"]:
        k = event["step"]
        # obs[k] is read before the next packet. t[k-1] is the latest physics update.
        carrying = bool(contact[k-5:k].all())
        expect = "place" if carrying else "regrasp"
        checks.append(dict(**event, held=carrying, height_mm=round(float(height[k-1]),2),
                           peak_mm=round(float(height[last:k].max()),2),
                           both_lifted_s=longest(contact[last:k])/20,
                           offset_mm=round(float(np.linalg.norm(t[k-1,:2])),2),
                           correct=event["applied"]["decision"]==expect,
                           unaided_correct=event["unaided"]["decision"]==expect))
        last = k
    return dict(held=held,released=released,placed=bool(held and released and centered),
                max_mm=round(float(height.max()),2), final_mm=round(float(np.linalg.norm(xy-goal)),2),
                checks=checks, unexpected=unexpected, error=events.get("error"))


def summarize(base):
    def read(path):
        return json.loads((base/path).read_text())
    layout = read("scenes/layout.json")
    cases = layout["cases"]
    events = read("control/events.json")
    hits = read("control/contacts.json")
    recheck = read("control/recheck.json") if (base/"control/recheck.json").exists() else {}
    actions = read("actions.json")
    targets = read("orientation/targets.json")
    retry_path = "control/retry/orientation/targets.json"
    retry = read(retry_path) if (base/retry_path).exists() else []
    with np.load(base/"control/results.npz") as state:
        logs = state["log"]
        actual = state["points"][:,1:1+state["pred"].shape[0]*16]
        sent = state["pred"].transpose(1,0,2,3).reshape(len(cases),-1,7)
        sent[:,:,6] /= 1000
        n = len(logs)-120
        np.testing.assert_allclose(actual[:,:n],sent[:,:n],atol=1e-8)
        assert np.isfinite(logs).all() and len(state["pose"])==3*len(logs)
    assert len(cases)==len(events)==len(hits)==logs.shape[1]
    rows = []
    for i,c in enumerate(cases):
        assert events[i]["index"] == i
        start = np.array([c["x_mm"],c["y_mm"]])
        result = metrics(logs[:,i],start,np.array(layout["goal_mm"]),events[i],hits[i])
        for check in result["checks"]:
            if recheck:
                offline = recheck[check["image"]]
                expected = "place" if check["held"] else "regrasp"
                check["offline"] = dict(**offline,correct=offline["decision"]==expected)
        call = actions["results"][c["id"]-1].get("call",{})
        choice = targets[c["id"]-1]
        retry_id = events[i].get("retry_id")
        if retry_id is not None:
            # Same state as the new RGB capture, independent of the previous estimate.
            shift = logs[PARK-1,i,:2]
            estimate = retry[retry_id-1].get("pose")
            result["retry_pose"] = estimate
            result["retry_shift_mm"] = round(float(np.linalg.norm(shift)),2)
            result["retreat_drift_mm"] = round(float(np.linalg.norm(shift-logs[REVIEW-1,i,:2])),2)
            if estimate:
                error = np.linalg.norm(np.asarray(estimate[:2])-start-shift)
                result["retry_xy_error_mm"] = round(float(error),2)
        expected_end = "top" if c["head"]=="left" else "bottom"
        rows.append(dict(**c,**result,retry_id=retry_id,
                         raw_call=call, fitted_pose=choice.get("pose"),
                         fitted_face=choice.get("face"),fitted_head=choice.get("head"),
                         raw_end_ok=call.get("end")==expected_end,
                         raw_face_ok=call.get("face")==c["face"],
                         fitted_ok=choice.get("face")==c["face"] and choice.get("head")==c["head"]))
    first = [r["checks"][0] for r in rows if r["checks"]]
    second = [r["checks"][1] for r in rows if len(r["checks"])==2]
    groups = {}
    for name in ("none","miss","slip"):
        g = [r for r in rows if r["fault"]==name]
        groups[name] = dict(n=len(g),placed=sum(r["placed"] for r in g),
                            retries=sum(r["retry_id"] is not None for r in g),
                            extra_contact=sum(bool(r["unexpected"]) for r in g))
    totals = dict(n=len(rows),placed=sum(r["placed"] for r in rows),
                  queries=len(first+second),correct=sum(e["correct"] for e in first+second),
                  unaided=sum(e["unaided_correct"] for e in first+second),
                  offline_correct=sum(e["offline"]["correct"] for e in first+second) if recheck else None,
                  first_queries=len(first), second_queries=len(second),
                  first_correct=sum(e["correct"] for e in first),
                  first_unaided=sum(e["unaided_correct"] for e in first),
                  second_correct=sum(e["correct"] for e in second),
                  mean_review_seconds=round(float(np.mean([e["applied"]["seconds"] for e in first+second])),2)
                  if first else None, groups=groups)
    summary = dict(simulation_only=True,validation=layout.get("validation",False),
                   physics_hz=240,control_hz=20,duration_s=len(logs)/20,
                   totals=totals,rows=rows)
    (base/"control/scores.json").write_text(json.dumps(summary,indent=2,allow_nan=False))
    print(json.dumps(totals,indent=2))
    for r in rows:
        print(r["id"],r["fault"],r["placed"],r["final_mm"],r["unexpected"],r["error"],
              [(k["held"],k["applied"]["decision"]) for k in r["checks"]])
    return summary


if __name__=="__main__":
    summarize(Path(sys.argv[1]))
