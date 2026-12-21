"""Offline planning from the face-up AG-105 trial. All input is recorded locally."""
import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from sim_ros2 import pico_right as right

SOURCE = Path(__file__).resolve().parents[1]/"calibration/c6_ros2/validation/nailong_20261217/face_up"


def observations():
    data = json.loads((SOURCE/"summary.json").read_text())
    last = data["independent_readback"]
    steps = data["steps"]
    if (not last["held"] or not all(v == 2 for v in last["states"])
            or any(v["registers"]["0x0201"] != 1 for v in steps[:-1])
            or steps[-1]["registers"] != last["gripper"] or steps[-1]["command"] != last["jaw_command"]):
        raise ValueError("Unconfirmed grip in calibration records")
    rows = [json.loads(line) for line in (SOURCE/"trace.jsonl").read_text().splitlines()]
    held = [r for r in rows if r.get("gripper") == last["gripper"]]
    q = np.array(held[-1]["q_deg"])
    np.testing.assert_allclose([r["q_deg"] for r in held], np.tile(q,(len(held),1)), atol=.015, rtol=0)
    widths = np.array([data["initial"]["gap_mm"]] + [v["measured_mm"] for v in steps])*.001
    if not np.all(np.diff(widths)<0):
        raise ValueError("Expected monotone close")
    return q, widths, last


def transfer(c, stage, approach, shift):
    """Recreate the static squeeze, then translate the held pose without re-closing."""
    held_q, widths, reading = observations()
    tips = right.metal_tips(stage)
    path = []
    prev = c.buffered()

    def add(label, angles, gap):
        nonlocal prev
        pt = np.array([[*angles, gap]])
        if np.any(abs(pt[0,:6]-prev[0,:6]) > c.speed[0]*.05):
            raise ValueError("Joint rate exceeded in "+label)
        c.guard.segment(prev,pt,label)
        path.append((label,pt))
        prev = pt

    for label, pt in approach:
        add(label, (prev[0,:6]+pt[0,:6])*.5, (prev[0,6]+pt[0,6])*.5)
        add(label, pt[0,:6], pt[0,6])
    np.testing.assert_allclose(prev[0,:6], held_q, rtol=0, atol=.015)
    np.testing.assert_allclose(prev[0,6], widths[0], atol=.0001)
    for end in widths:
        start = prev[0,6]
        for w in np.linspace(start,end,7)[1:]:
            add("close",held_q,w)
        for _ in range(4):
            add("close",held_q,end)
    for _ in range(24):
        add("grip",held_q,widths[-1])

    from sim_ros2.pico_motion import Motion
    frames = c.guard.forward(c.guard.angles(prev))[0]
    start = right.midpoint(frames,tips)
    np.testing.assert_allclose(start*1000,reading["tip_mm"],atol=.015,rtol=0)
    pivot = np.linalg.solve(frames[7],np.r_[start,1.])
    ik = Motion(c.guard,c.limits,held_q,pivot)
    rotation = Rotation.from_matrix(frames[7,:3,:3])
    position = start
    def leg(label, n, dest, gap):
        nonlocal position
        opening = prev[0,6]
        for u in np.arange(1,n+1)/n:
            a = u**3*(10-15*u+6*u*u)
            w = opening + a*(gap-opening)
            q = prev[0,:6]
            links = c.guard.forward(c.guard.angles(np.array([[*q,w]])))[0]
            local = np.linalg.solve(links[7],np.r_[right.midpoint(links,tips),1.])
            p = position+a*(dest-position)+rotation.apply((pivot-local)[:3])
            add(label,ik.solve(0,q,p,rotation),w)
        position = dest

    probe = start+[0,0,.015]
    high = start+[0,0,.085]
    delta = np.r_[shift,0.]
    leg("lift",40,probe,widths[-1])
    leg("lift",20,probe,widths[-1])
    leg("lift",94,high,widths[-1])
    leg("carry",352,high+delta,widths[-1])
    leg("lower",108,start+delta,widths[-1])
    for _ in range(12):
        add("lower",prev[0,:6],widths[-1])
    # Keep both fingertips at the supported height. A fixed wrist would
    # pull the plush upward as the four-bar mechanism retracts.
    leg("open",80,position,widths[0])
    leg("open",80,position,.120)
    leg("retreat",108,position+[0,0,.085],approach[0][1][0,6])
    leg("rest",32,position,approach[0][1][0,6])
    return path


def report(out, result, log, toy):
    """Separate the simulator's preload sequence from the already-held continuation."""
    q, widths, reading = observations()
    data = json.loads((out/"flat-path.json").read_text())
    points = data['points']
    start = next(i for i,p in enumerate(points) if p['phase']=='lift')
    held = points[start-1]
    np.testing.assert_allclose(held['joints_deg'],q)
    np.testing.assert_allclose(held['gap_mm'],reading['gap_mm'])
    probe = log[start+59]
    if not probe['contacts'] or probe['table'] or probe['delta_mm'][2]<=0:
        raise ValueError("Trial lift did not clear the table")
    result.update(grasp_gap_mm=reading['gap_mm'],
                  grasp_local_mm=(toy.REST_ROTATION.inv().apply(
                      np.subtract(held['tip_world_mm'],result['start_mm']))).tolist(),
                  measured_tip_mm=reading['tip_mm'],
                  head_travel_mm=toy.HEAD_TRAVEL*1000, assumed_head_k_N_m=toy.HEAD_K,
                  assumed_reference_mm=toy.PROFILE.reference*1000,
                  assumed_patch_radius_mm=toy.PROFILE.patch_radius*1000,
                  assumed_min_patch_radius_mm=toy.PROFILE.min_patch_radius*1000,
                  probe_lift_mm=probe['delta_mm'][2], probe_hold_s=1.,
                  continuation="held-path.json", continuation_seconds=(len(points)-start)/20)
    data.update(initial=dict(held,issue_ms=0), measured_register=reading['gripper']['0x0202'],
                latched_target_register=reading['jaw_command'],
                gap_semantics="Simulated gap in mm. Preserve existing grip until supported release.",
                points=[dict(p,issue_ms=p['issue_ms']-held['issue_ms']) for p in points[start:]])
    (out/"held-path.json").write_text(json.dumps(data,allow_nan=False,indent=2))
