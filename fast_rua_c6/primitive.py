"""C6 Cartesian tool adapter. This process accepts data, never model-written code."""
from contextlib import nullcontext
from pathlib import Path
import json
import ctypes as ct
import os
import signal
import sys
import time

import numpy as np
from scipy.spatial.transform import Rotation, Slerp
from pxr import Usd
import rclpy
from rclpy.signals import SignalHandlerOptions

from c6_tcp import MOUNT, orientation
from g6_clearance import ClearanceError
from parallel_feedback import ParallelPair
from placement_motion import min_jerk, placement_profile, seating_step
from pico_device import Cabinet, Mock, ReadOnly, STOPPED
from pico_guard import Guard, Request, PERIOD, Q_TOL, require
from read_pose import check, connection
from force_watch import ForceWatch, read_wrench
from rua_harness.benches.pose import angles_of
from sim_ros2.pico_motion import Motion
from sim_ros2.pico_right import metal_tips, midpoint

OUT=Path(os.environ["OUT"])
JOB=OUT.parent
STAGE="sim_ros2/flat_d455.usda"


class PrimitiveGuard(Guard):
    # A wrist rotation showed 0.11522 deg between the reported TCP and encoder FK.
    MOVING_TCP_ANGLE_DEG = .12

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._planned = set()

    def check_plan(self, points, where):
        # Invalidate before checking. Only a complete proof for both mounting
        # orientations may be reused, and only within this one primitive.
        self._planned.clear()
        points = np.asarray(points, dtype=np.float64)
        for model in self.models:
            model.single_arm_segments(points[:-1], points[1:], where)
        keys = [p.tobytes() for p in points]
        self._planned.update(zip(keys, keys[1:]))

    def authorize(self, cmd):
        require(self.candidate is None and self.submitted is None,"unresolved target")
        pt=cmd.point(self.curve)
        self.limits(pt[0,:6])
        require(np.all(abs(pt[0,:6]-self.last_goal[0,:6]) <= self.joint_rate*PERIOD),"arm rate")
        # Match all six joints AND the opening bit-for-bit. The measured
        # encoder-to-target sweep is normally different from the planned one.
        end = pt.tobytes()
        missing = {}
        for point in (self.actual, self.last_goal):
            key = (point.tobytes(), end)
            if key not in self._planned:
                missing[key] = point[0]
        if missing:
            starts = np.array(list(missing.values()))
            ends = np.broadcast_to(pt, starts.shape)
            for model in self.models:
                model.single_arm_segments(starts, ends, "live primitive")
        self.candidate=(cmd,)
        return len(missing)

    def claim(self, cmd):
        proof,self.candidate=self.candidate,None
        require(proof and proof[0] is cmd and self.submitted is None,"unverified target")
        self.submitted=proof


def pose(guard, stage):
    model=guard.models[0]
    links=model.forward(model.angles(guard.actual))[0]
    tool=links[7]
    at=midpoint(links,metal_tips(stage))
    return {"at":at.tolist(),"angles":list(angles_of(tool[:3,:3]@MOUNT.T)),
            "width_m":guard.width/1000,"holding":guard.held_at is not None,
            "fully_open":guard.held_at is None and max(guard.jaw,guard.command_reg)>=guard.curve.register(guard.curve.high),
            "jaw":guard.jaw,"command":guard.command_reg,
            "goal_width_m":guard.curve.mm(guard.command_reg)/1000,
            "q_deg":guard.actual[0,:6].tolist(),"link6":links[6].tolist()}



def force_feedback(device):
    """Sample the cabinet wrench at rest, without taring or changing control mode."""
    if isinstance(device, Mock):
        return {"available": False, "reason": "mock has no measured wrench"}
    raw, control = [], []
    for index in range(5):
        due = time.monotonic() + PERIOD
        sample = read_wrench(device.sdk, device.handle)
        if not sample["available"]:
            return sample
        raw.append(sample["raw"])
        control.append(sample["control"])
        if index < 4:
            time.sleep(max(0., due - time.monotonic()))
    return {"available": True, "samples": len(raw),
            "raw": np.median(raw, axis=0).tolist(),
            "control": np.median(control, axis=0).tolist(),
            "raw_span": np.ptp(raw, axis=0).tolist(),
            "control_span": np.ptp(control, axis=0).tolist(),
            "mode": sample["mode"],
            "units": "cabinet native; axes/units not independently calibrated"}


def prepare_contact(device, request, before, points):
    if request.get("force_delta") is None:
        return None
    threshold = float(request["force_delta"])
    if not np.isfinite(threshold) or threshold <= 0 or request["action"] != "goto":
        raise ValueError("invalid contact threshold")
    baseline = force_feedback(device)
    if not baseline["available"]:
        raise ValueError("force feedback unavailable")
    fast = request.get("approach_speed")
    contact = {"status": "pending", "threshold": threshold, "baseline": baseline,
               "placement": fast is not None}
    if fast is not None:
        distance = np.linalg.norm(np.subtract(request["xyz"], before["at"]))
        search = min(float(request.get("search_m", 0.)), distance)
        contact["seat_step"] = seating_step(distance, float(fast), float(request["speed"]),
                                            PERIOD, len(points), search)
        if search:
            limit = request["xyz"][2]
            contact.update(search_m=search, search_limit_z=limit, probe_start_z=limit+search,
                           seat_z=request.get("seat_z", limit+search))
    return contact


def settled_contact(contact, sample):
    """Separate the last moving sample from the load remaining after halt."""
    contact["settled"] = sample
    if sample["available"]:
        delta = np.subtract(sample["raw"], contact["baseline"]["raw"])
        contact.update(settled_raw_delta=delta.tolist(),
                       settled_force_change_norm=float(np.linalg.norm(delta[:3])),
                       settled_torque_change_norm=float(np.linalg.norm(delta[3:])))


def path(guard,stage,request):
    model=guard.models[0]
    q0=guard.actual[0,:6].copy()
    links=model.forward(model.angles(guard.actual))[0]
    offset=np.linalg.solve(links[7],np.r_[midpoint(links,metal_tips(stage)),1.])
    solver=Motion(model,guard.motion.limits,q0,offset)
    start,rot,_=solver.tool(0,q0)
    target=np.asarray(request["xyz"],float)
    require(target.shape==(3,) and np.isfinite(target).all(),"invalid target")
    endrot=orientation(request["angles"])
    speed=request.get("speed")
    speed=.08 if speed is None else float(speed)
    require(np.isfinite(speed) and .01<=speed<=.30,"speed must be 0.01..0.30 m/s")
    # Validate reachability first so an unbounded numeric input cannot allocate
    # a trajectory. Actual interpolation is limited by the cabinet joint rates.
    solver.solve(0,q0,target,endrot)
    arc=request.get("arc")
    if arc:
        center=np.asarray(arc["center"],float)
        axis=np.asarray(arc["axis"],float)
        theta=float(arc["angle"])
        require(center.shape==(3,) and axis.shape==(3,) and np.isfinite(center).all() and
                np.isfinite(axis).all() and np.linalg.norm(axis)>0 and np.isfinite(theta) and abs(theta)<=180,"invalid arc")
        axis=axis/np.linalg.norm(axis)
        length=abs(np.radians(theta))*np.linalg.norm(np.cross(axis,start-center))
        rotation_length=abs(np.radians(theta))
        def sample(s):
            turn=Rotation.from_rotvec(axis*np.radians(theta)*s)
            return center+turn.apply(start-center),turn*rot
    else:
        length=np.linalg.norm(target-start)
        rotation_length=(rot.inv()*endrot).magnitude()
        interpolate=Slerp([0.,1.],Rotation.concatenate([rot,endrot]))
        def sample(s):
            return start+(target-start)*s,interpolate(s)
    progress = min_jerk
    frames = 1.875 * 20 * max(length/speed, rotation_length/.6)
    if request.get("approach_speed") is not None:
        fast = float(request["approach_speed"])
        require(not arc and request.get("force_delta") is not None and target[2] < start[2]
                and speed <= fast <= .30, "invalid placement approach")
        # A fresh idle read can put the fingers just inside the probe interval.
        search = min(float(request.get("search_m", 0.)), length)
        seconds, progress = placement_profile(length, fast, speed, PERIOD, search)
        frames = max(seconds, 1.875 * rotation_length / .6) / PERIOD
    n=max(20,int(np.ceil(frames)))
    while True:
        points=[]
        q=q0.copy()
        peak=0.
        fractions = progress(np.arange(1,n+1)/n)
        fractions[-1] = 1.
        for fraction in fractions:
            p,r=sample(fraction)
            candidate=solver.solve(0,q,p,r)
            guard.limits(candidate)
            peak=max(peak,float(np.max(abs(candidate-q)/(guard.joint_rate*PERIOD))))
            points.append(candidate)
            q=candidate
        arm = np.column_stack((points, np.full(n, guard.actual[0, 6])))
        guard.check_plan(np.vstack((guard.actual, arm)), "planned primitive")
        if peak<=1:
            return points
        n=int(np.ceil(n*peak))+1


def stopped():
    return (JOB/"stop.request").exists() or (OUT/"stop.request").exists()


def stationary(d):
    g=d.guard
    for _ in range(8):
        if not isinstance(d,Mock):d.sample_bus()
        row=d.read()
        d.idle(np.array(row["q_deg"]))
        g.feedback(row,running=False)
        if not isinstance(d,Mock):time.sleep(PERIOD)
    d.free_slot()


def stream(d,pair,points,goal,trace_path=None,contact=None):
    g=d.guard
    mock=isinstance(d,Mock)
    q0=g.actual[0,:6].copy()
    pending=[Request("start",tuple(q0),g.jaw)]
    if goal is not None and goal!=g.command_reg:
        pending.append(Request("jaw",tuple(q0),goal))
    pending.extend(Request("arm",tuple(q),g.jaw) for q in points)
    # Complete the existing jaw command using stationary streaming frames;
    # the ordinary guard accepts physical contact before the requested gap.
    pending.extend(Request("arm",tuple(points[-1] if points else q0),g.jaw)
                   for _ in range(12 if goal is None else 48))
    last=0.;due=time.monotonic();i=0;waited=False;index=0
    trace=[]
    at_goal = False
    completed = False
    watch = ForceWatch(contact) if contact is not None and not mock else None
    try:
        # Establish independent readback while stationary, before timing an arm frame.
        initial = {}
        if watch and watch.wait(initial, after=0., deadline=time.monotonic()+4.):
            trace.append(initial)
        while index<len(pending) and (not watch or contact["status"] == "pending"):
            if stopped():raise InterruptedError("task stopped")
            if watch and trace:
                if watch.wait(trace[-1], due):
                    break
            elif not mock:
                time.sleep(max(0,due-time.monotonic()))
            due=time.monotonic()+PERIOD
            active=d.active
            row=d.read() if mock else pair.frame(pair.index,None,streaming=active)
            if not trace:
                row.update(initial)
            trace.append(row)
            contact_reached = watch and watch.wait(row)
            require(row["path_status"] in STOPPED or (active and row["path_status"]==1 and row["path_index"]==d.path_index),"foreign path")
            require(row["speed"]==g.status["speed"],"cabinet speed changed")
            wait=active and i==1 and row["mode"]==103 and not row["moving"] and row["path_status"] in STOPPED
            require(not waited or row["mode"]!=103,"start unconfirmed")
            g.feedback(row,running=active and not wait)
            waited=wait;i+=1
            if contact_reached:break
            if wait:continue
            if index > len(points) and goal is None and contact is None and points:
                # All trajectory points were acknowledged. End only redundant
                # holds once two consecutive encoder samples match the final
                # command. Force-monitored moves retain the full sampling tail.
                matched = np.max(abs(g.actual[0, :6] - points[-1])) <= Q_TOL
                row["hold"] = True
                if matched and at_goal:
                    break
                at_goal = matched
            cmd=pending[index]
            if cmd.kind=="arm":
                cmd=Request("arm",cmd.joints,g.jaw)
            checking = time.monotonic()
            row["checked_segments"] = g.authorize(cmd)
            row["authorize_ms"] = (time.monotonic() - checking) * 1000
            if not mock:
                if watch and watch.wait(row, last + PERIOD):
                    break
                if not watch:
                    time.sleep(max(0,last+PERIOD-time.monotonic()))
                d.refresh_bus_for_submit(cmd, row)
                if watch and watch.wait(row, after=max(last, time.monotonic()-.100),
                                        deadline=row["received"]+.100):
                    break
                if watch:
                    row["wrench"] = contact["sample"]
                require(time.monotonic()-row["received"]<.100,"stale feedback")
            if stopped():raise InterruptedError("task stopped")
            last=time.monotonic()
            if watch and cmd.kind == "arm" and index == contact.get("seat_step"):
                # Index zero seeds a goto. Only actual submissions advance index.
                contact["seat_started"] = last
                row["seat_start"] = True
            d.submit(cmd)
            g.accepted(cmd,i)
            index+=1
            if watch and watch.wait(row):
                break
            # The measured state, rather than the entire reserved jaw wait,
            # determines when the jaw action is complete.
            if goal is not None and index>=2 and cmd.kind=="arm" and g.jaw_since is None:
                break
        require(g.jaw_since is None,"gripper command incomplete")
        completed = contact is None or contact["status"] != "feedback_unavailable"
    finally:
        try:
            if d.active:
                start_halt = time.monotonic()
                stopped_ok = False
                try:
                    d.stop()
                    stopped_ok = True
                finally:
                    if watch:
                        watch.disconnect()
                    if mock:d.verify_halt()
                    elif completed and stopped_ok:
                        d.verify_halt(after_drop=True, sample_period=PERIOD)
                    else:d.verify_halt(after_drop=True)
                    if trace:
                        trace[-1]["halt_ms"] = (time.monotonic() - start_halt) * 1000
                        if watch and contact["status"] in ("contact_detected", "early_contact"):
                            trace[-1]["sample_to_stop_ms"] = (start_halt - contact["sample"]["time"]) * 1000
        finally:
            if watch:
                watch.close()
            (trace_path or (OUT/"trace.json")).write_text(json.dumps(trace))
    if contact is not None:
        # The first submission only seeds the stream; the tail holds the final pose.
        contact["arm_steps"] = min(len(points), max(0, index - 1))
        if contact["status"] == "pending":
            contact["status"] = "search_exhausted" if contact.get("search_m") else "target_reached"
        # No extra SDK traffic on the streaming path. The arm has halted and
        # verify_halt has completed. Never convert this reading into a release.
        if contact["status"] != "feedback_unavailable" and not stopped():
            settled_contact(contact, force_feedback(d))
            if contact.get("placement") and contact["settled"]["available"] and not stopped():
                contact["recheck"] = force_feedback(d)
    return index


def plan_request(g,stage,request):
    action=request["action"]
    if action=="goto":
        return path(g,stage,request),None
    if action=="gripper":
        goal=g.curve.register(float(request["width_mm"]))
        q=g.actual[0,:6]
        pt=Request("jaw",tuple(q),goal).point(g.curve)
        g.check_plan(np.vstack((g.actual, pt)), "planned jaw")
        return [],goal
    raise ValueError("unknown primitive")


def recover_empty_jaw(stage, link):
    """Explicit operator-requested stationary opening after a latched drop."""
    device = ReadOnly(stage, *link, grasp=True, manual_recovery=True)
    g = device.guard
    stationary(device)
    require(g.held_at is None and g.jaw_since is None and g.command_reg == g.jaw,
            "empty jaw not stationary")
    goal = g.curve.register(145.)
    if g.jaw == goal and not g.dropped:
        return {"state": pose(g, stage), "steps": 0}
    require(g.jaw < goal, "jaw already at full opening")
    request = Request("jaw", tuple(g.actual[0, :6]), goal)
    for model in g.models:
        model.segment(g.actual, request.point(g.curve), "stationary empty opening")
    require(not stopped(), "operator stopped")
    sdk, handle = link
    sdk.cr_set_int16RegValue.argtypes = [ct.c_int, ct.c_uint, ct.c_uint, ct.POINTER(ct.c_int)]
    check(sdk.cr_set_int16RegValue, handle, 103, 1, (ct.c_int * 1)(goal))
    g.record_goal(request, 0)
    print("OPEN_ACK", goal, flush=True)
    with (OUT / "trace.jsonl").open("w", buffering=1) as trace:
        stable = 0
        for _ in range(100):
            time.sleep(PERIOD)
            device.sample_bus()
            row = device.read()
            row["received"] = time.monotonic()
            print(json.dumps(row), file=trace)
            require(row["mode"] == 103 and not row["moving"] and row["path_status"] in STOPPED,
                    "arm no longer stationary")
            g.feedback(row, running=False)
            if g.jaw_since is None and not g.dropped and row["gripper"]["0x0201"] == 1:
                stable += 1
                if stable == 8:
                    device.idle(g.actual[0, :6])
                    device.free_slot()
                    return {"state": pose(g, stage), "steps": 0, "confirmed": stable}
            else:
                stable = 0
    raise RuntimeError("opening not confirmed")


def request_error(mode, request):
    action = request.get("action")
    if mode == "state":
        return None if action == "state" else "state mode requires a state request"
    if mode not in ("preview", "move") or action not in ("goto", "gripper"):
        return f"invalid primitive mode/action: {mode}/{action}"
    return None


def run(stage,mode,request,link):
    mock=mode=="mock"
    error = None if mock else request_error(mode, request)
    if error:
        return {"steps": 0, "error": error}
    if mock:
        ref,status,*_=json.loads((JOB/"snapshot.json").read_text())
        d=Mock(stage);d.record=ref;d.status=status
        d.q=np.array(ref["q_deg"]);d.jaw=d.command=ref["gripper"][-1]["0x0202"]
    else:
        d=(Cabinet if mode=="move" else ReadOnly)(stage,*link,grasp=True)
    g=d.guard=PrimitiveGuard(stage,d.record,d.status,grasp=True)
    stationary(d)
    before=pose(g,stage)
    action=request["action"]
    if action=="state":
        if request.get("force"):
            before["force"]=force_feedback(d)
        return {"state":before,"steps":0}
    try:
        points,goal=plan_request(g,stage,request)
        if goal is not None and goal==g.command_reg:
            return {"state":before,"steps":0}
    except (ClearanceError,ValueError) as error:
        return {"state":before,"steps":0,"error":str(error)}
    if mode=="preview":
        return {"state":before,"steps":len(points),"dry_run":True}
    pair=None if mock else ParallelPair(d)
    try:
        if pair:pair.ready()
        try:
            contact = prepare_contact(d, request, before, points)
        except ValueError as error:
            return {"state": before, "steps": 0, "error": str(error)}
        steps=stream(d,pair,points,goal,contact=contact)
    finally:
        if pair:pair.close()
    if not mock:
        # The SDK permits one connection per process. A separate readback
        # connection is opened by main only after the write handle is closed.
        result = {"steps":steps,"readback_pending":True}
        if contact is not None:
            result["contact"] = contact
        return result
    row=d.read()
    g.actual=np.array([[*row["q_deg"],g.curve.mm(row["gripper"]["0x0202"])/1000]])
    return {"state":pose(g,stage),"steps":steps}


def idle_feedback(device,pair,*,after_motion=False):
    """Fresh paired feedback for an already initialized, stopped cabinet."""
    g=device.guard
    row=device.read() if isinstance(device,Mock) else pair.frame(pair.index,None,streaming=False)
    require(row["mode"]==103 and not row["moving"] and row["path_status"] in STOPPED,
            "cabinet not stationary")
    require(row["speed"]==g.status["speed"],"cabinet speed changed")
    g.feedback(row,running=False,stopping=after_motion)
    device.idle(g.actual[0,:6])
    device.free_slot()
    if after_motion:
        g.stopped()
    return row


def session_request(device, pair, stage, mode, request, call, readonly):
    error = request_error(mode, request)
    if readonly and mode == "move":
        error = "read-only session"
    if error:
        return {"steps": 0, "error": error}

    g = device.guard
    started = time.monotonic()
    idle_feedback(device, pair)
    before = pose(g, stage)
    ready = time.monotonic()
    timing = {"idle": (ready - started) * 1000}
    result = {"state": before, "steps": 0, "timing_ms": timing}
    if mode == "state":
        if request.get("force"):
            before["force"] = force_feedback(device)
            timing["force"] = (time.monotonic() - ready) * 1000
        return result
    try:
        points, goal = plan_request(g, stage, request)
    except (ClearanceError, ValueError) as exc:
        return dict(result, error=str(exc))
    finally:
        timing["plan"] = (time.monotonic() - ready) * 1000
    if mode == "preview":
        return dict(result, steps=len(points), dry_run=True)
    if goal is not None and goal == g.command_reg:
        return result
    try:
        preparing = time.monotonic()
        contact = prepare_contact(device, request, before, points)
    except ValueError as exc:
        return dict(result, error=str(exc))
    finally:
        timing["contact_setup"] = (time.monotonic() - preparing) * 1000
    steps = stream(device, pair, points, goal, call / "trace.json", contact=contact)
    stopped_at = time.monotonic()
    idle_feedback(device, pair, after_motion=True)
    result.update(state=pose(g, stage), steps=steps)
    timing["readback"] = (time.monotonic() - stopped_at) * 1000
    if contact is not None:
        result["contact"] = contact
    return result


def run_session(stage,mode,link):
    mock=mode=="session_mock"
    readonly=mode=="session_read"
    if mock:
        ref,status,*_=json.loads((JOB/"snapshot.json").read_text())
        device=Mock(stage)
        device.record,device.status=ref,status
        device.q=np.array(ref["q_deg"])
        device.jaw=device.command=ref["gripper"][-1]["0x0202"]
    else:
        device=(ReadOnly if readonly else Cabinet)(stage,*link,grasp=True)
    device.guard=PrimitiveGuard(stage,device.record,device.status,grasp=True)
    stationary(device)
    pair=None if mock else ParallelPair(device)
    try:
        if pair:pair.ready()
        print("RUA_READY",flush=True)
        for index,line in enumerate(sys.stdin):
            if stopped():break
            request_id=None
            call=OUT/f"call-{index:04d}"
            call.mkdir()
            try:
                envelope=json.loads(line)
                if envelope.get("close") is True:
                    break
                request_id=envelope["id"]
                request=envelope["request"]
                requested_mode=envelope["mode"]
                (call/"request.json").write_text(json.dumps(envelope,allow_nan=False))
                result = session_request(device, pair, stage, requested_mode, request, call, readonly)
                (call/"result.json").write_text(json.dumps(result,allow_nan=False))
                print("RUA_RESPONSE "+json.dumps({"id":request_id,"result":result},allow_nan=False),flush=True)
            except BaseException as error:
                reason = exception_chain(error)
                print("RUA_RESPONSE "+json.dumps({"id":request_id,"fatal":reason},ensure_ascii=False),flush=True)
                (call/"error.txt").write_text(reason)
                raise
    finally:
        try:
            if not mock and getattr(device,"active",False):
                try:device.stop()
                finally:device.verify_halt(after_drop=True)
        finally:
            if pair:pair.close()


def exception_chain(error):
    # A halt/verification failure in finally must not hide the original fault.
    parts = []
    while error is not None:
        parts.append(f"{type(error).__name__}: {error}")
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    return " → ".join(reversed(parts))


if __name__=="__main__":
    mode=sys.argv[1]
    require(mode in ("state","preview","move","mock","session","session_read","session_mock","recover") and OUT.name==mode,"invalid mode")
    signal.signal(signal.SIGTERM,lambda *_:(OUT/"stop.request").touch())
    rclpy.init(args=[],signal_handler_options=SignalHandlerOptions.NO)
    try:
        stage=Usd.Stage.Open(STAGE)
        if mode == "recover":
            with connection() as link:
                result = recover_empty_jaw(stage, link)
            (OUT / "result.json").write_text(json.dumps(result))
            print(json.dumps(result), flush=True)
        elif mode.startswith("session"):
            with (nullcontext(None) if mode=="session_mock" else connection()) as link:
                run_session(stage,mode,link)
            print("RUA_CLOSED",flush=True)
        else:
            request=json.loads((JOB/"request.json").read_text())
            with (nullcontext(None) if mode=="mock" else connection()) as link:
                result=run(stage,mode,request,link)
            if result.pop("readback_pending",False):
                with connection() as link:
                    reader=ReadOnly(stage,*link,grasp=True)
                    stationary(reader)
                    result["state"]=pose(reader.guard,stage)
            (OUT/"result.json").write_text(json.dumps(result))
            print(json.dumps(result),flush=True)
    finally:
        rclpy.try_shutdown()
