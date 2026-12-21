"""Isolated Isaac Python process: one requested Cartesian primitive -> joint samples.
No camera, task, object or goal arguments. Uses the C6 calibration/IK only.
"""
import json
import math
import sys
import numpy as np
from scipy.spatial.transform import Rotation as R, Slerp
from rua_harness.benches.pose import rotation_of, nearest, angles_of
from g6_clearance import ClearanceError
from sim_ros2.plan_table_batch import Planner
from sim_ros2.pico_right import midpoint

HZ = 20
# C6 local Z is the approach axis; official Robot uses X as the approach.
MOUNT = rotation_of(90,0,0).T @ np.diag([1.,-1.,-1.])


def orientation(angles):
    return R.from_matrix(rotation_of(*angles) @ MOUNT)


def xyz(x):
    if not isinstance(x,(tuple,list)) or len(x)!=3 or not all(type(v) in (int,float) for v in x):
        raise ValueError("Expected a 3-vector of numbers")
    a=np.asarray(x,float)
    if not np.isfinite(a).all():
        raise ValueError("Non-finite vector")
    return a


def gap(opening, prev, full):
    if opening is None:
        return prev
    if opening=="open":
        return full
    if opening=="close":
        return .00005
    if type(opening) in (float,int) and 0<=opening<=1:
        return max(.00005,full*opening)
    raise ValueError("Opening must be open, close or a fraction in [0,1]")


def path(robot,request):
    cmd=request["action"]
    op=cmd["name"]
    initial=np.array(request["last"],float)
    q=initial[:6].copy()
    width=float(initial[6])/1000
    angles=request["angles"]
    start,rotation,_=robot.ik.tool(0,q)
    start=start+rotation.apply((robot.offset(width)-robot.pivot)[:3])
    target=start.copy()
    end=rotation
    opening=gap(cmd.get("grip"),width,robot.opened)
    speed=cmd.get("speed")
    if speed is None:
        speed=.080
    if type(speed) not in (int,float) or not .01<=speed<=.30:
        raise ValueError("speed in 0.01..0.30 m/s")
    if op=="wait":
        n=cmd["n"]
        if type(n)!=int or not 1<=n<=400:
            raise ValueError("Wait for 1..400 simulation control ticks")
        return dict(points=[initial.tolist()]*n,angles=angles,at=start.tolist())
    if op=="goto":
        if cmd["xyz"] is not None:
            target=xyz(cmd["xyz"])
        if cmd["by"] is not None:
            if cmd["xyz"] is None:
                target=xyz(request["actual"])
            target+=xyz(cmd["by"])
        angles=[angles[j] if cmd[k] is None else cmd[k] for j,k in enumerate(("pitch","yaw","roll"))]
        end=orientation(xyz(angles))
    elif op=="gripper":
        opening=gap(cmd["opening"],width,robot.opened)
    elif op=="home":
        target=robot.home
        end=robot.down
        angles=[90.,0.,0.]
    elif op=="arc":
        center=xyz(cmd["center"])
        axis=cmd["axis"]
        if isinstance(axis,str):
            axis=np.eye(3)[("x","y","z").index(axis)]
        else:
            axis=xyz(axis)
        theta=cmd["angle"]
        if type(theta) not in (float,int) or not abs(theta)<=180 or np.linalg.norm(axis)<1.e-8:
            raise ValueError("Arc needs a nonzero axis and at most 180 degrees")
        sweep=axis/np.linalg.norm(axis)*math.radians(theta)
        turn=R.from_rotvec(sweep)
        target=center+turn.apply(start-center)
        end=turn*rotation
        angles=list(nearest(angles_of(end.as_matrix() @ MOUNT.T),angles))
    else:
        raise ValueError(f"Unknown motion {op}")

    distance=np.linalg.norm(np.cross(sweep,start-center)) if op=="arc" else np.linalg.norm(target-start)
    angle=(end*rotation.inv()).magnitude()
    # Peak derivative of the quintic time law is 1.875. A long request
    # exceeding the remaining episode is rejected atomically, never shortened.
    seconds=1.875*max(distance/speed,angle/.7,abs(opening-width)/.022)
    if not math.isfinite(seconds) or seconds*HZ>request["remaining"]:
        raise ValueError("Motion exceeds remaining episode time")
    n=max(4,math.ceil(seconds*HZ))
    t=np.arange(1,n+1,dtype=float)/n
    u=t**3*(10-15*t+6*t*t)
    turns=Slerp([0,1],R.concatenate([rotation,end]))(u)
    prev=np.array([[*q,width]])
    pts=[]
    err=0.
    for i,a in enumerate(u):
        ori=turns[i]
        p=(center+R.from_rotvec(a*sweep).apply(start-center) if op=="arc"
           else start+(target-start)*a)
        w=float(width+(opening-width)*a)
        # Pitch changes and jaw motion move the metal tips relative to the flange.
        pivot=p+ori.apply((robot.pivot-robot.offset(w))[:3])
        q=robot.ik.solve(0,q,pivot,ori)
        if (np.abs(q-prev[0,:6])*HZ>robot.rates).any():
            raise ClearanceError("Joint velocity limit")
        pt=np.array([[*q,w]])
        robot.guard.segment(prev,pt,op)
        links=robot.guard.forward(robot.guard.angles(pt))
        err=max(err,np.linalg.norm(midpoint(links[0],robot.tips)-p))
        pts.append([*q,w*1000])
        prev=pt
    if err>1.1e-6:
        raise ClearanceError("TCP tracking error")
    return dict(points=pts,angles=angles,at=target.tolist(),ik_error_mm=err*1000)


def send(obj):
    print("C6_TCP "+json.dumps(obj,allow_nan=False,separators=(",",":")),flush=True)


def preflight_angles(robot,request):
    """Offer IK feasibility information only. Never substitute a different motion."""
    action=request["action"]
    if action["name"]!="goto" or action["xyz"] is None or action.get("dry_run"):
        return []
    choices=[]
    for pitch in (90,75,60,45,30):
        if pitch==action.get("pitch"):
            continue
        try:
            path(robot,dict(request,action=dict(action,pitch=pitch)))
        except (ValueError,TypeError,OverflowError,ClearanceError,np.linalg.LinAlgError):
            continue
        choices.append(pitch)
    return choices


if __name__=="__main__":
    robot=Planner()
    send(dict(tips=robot.tips.tolist(),mount=MOUNT.tolist(),home=robot.home.tolist()))
    for line in sys.stdin:
        request=json.loads(line)
        try:
            send(path(robot,request))
        except ClearanceError as exc:
            send(dict(error=str(exc),feasible_pitch=preflight_angles(robot,request)))
        except (ValueError,TypeError,OverflowError,np.linalg.LinAlgError) as exc:
            send(dict(error=str(exc)))
