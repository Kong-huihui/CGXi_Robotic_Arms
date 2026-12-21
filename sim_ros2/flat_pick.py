"""Right C6 flat plush transfer in isolated Isaac Sim, never a hardware command."""
import json
import os
import time
import numpy as np
from scipy.spatial.transform import Rotation, Slerp

import g6_live as sim
from sim_ros2 import flat_toy as toy, pico_right as right, table_layout
from sim_ros2.pico_motion import Motion

TABLE_PICK = os.getenv("CGXI_TABLE_PICK") == "1"
MEASURED = os.getenv("CGXI_MEASURED_PICK") == "1"


def layout(recorder):
    if TABLE_PICK:
        start = np.array(table_layout.START)
        return start, np.array(table_layout.GOAL) - start
    return (toy.START if recorder is None else recorder.start), toy.SHIFT


def prepare(stage, *, recorder=None):
    guard = right.prepare(stage)
    start, _ = layout(recorder)
    if TABLE_PICK:
        table_layout.marker(stage, guard.table)
    toy.build(stage, guard.table, resting=True, start=start)
    if recorder is not None:
        recorder.setup(stage, side_camera(stage, None))
    return guard


def side_camera(stage, viewport):
    """Watch along tool -X, a quarter turn around the tool from the jaw axis."""
    from pxr import Gf, UsdGeom

    camera = UsdGeom.Camera.Define(stage, "/World/FlatPickSide")
    camera.CreateHorizontalApertureAttr(20.96)
    camera.CreateVerticalApertureAttr(13.10)
    camera.CreateFocalLengthAttr(26.)
    camera.CreateClippingRangeAttr(Gf.Vec2f(.01, 20.))
    transform = camera.AddTransformOp()
    tips = right.metal_tips(stage)
    plush = stage.GetPrimAtPath(toy.TOY)
    tool, left, right_pad = [stage.GetPrimAtPath(right.ARM + "/" + sim.BODIES[k])
                             for k in (7, 9, 11)]

    def update():
        cache = UsdGeom.XformCache()
        axis = cache.GetLocalToWorldTransform(tool).GetRow3(0).GetNormalized()
        ends = [cache.GetLocalToWorldTransform(p).Transform(Gf.Vec3d(*tip[:3]))
                for p, tip in zip((left, right_pad), tips)]
        aim = (ends[0] + ends[1]) * .5
        # Pull back during approach/withdrawal to keep both feet in frame.
        height = cache.GetLocalToWorldTransform(plush).ExtractTranslation()[2]
        separation = max(0., aim[2] - height - toy.GRASP_Z)
        aim[2] = .88 + .70 * (height - .847) + .14 * separation
        view = Gf.Matrix4d().SetLookAt(aim + (.56 + separation) * axis, aim, Gf.Vec3d(0, 0, 1))
        transform.Set(view.GetInverse())

    update()
    if viewport is not None:
        viewport.camera_path = str(camera.GetPath())
        viewport.display_options = 0
    return update


def table_camera(stage, viewport):
    """Keep pickup and release visible together in the inspection video."""
    from pxr import Gf, UsdGeom

    camera = UsdGeom.Camera.Define(stage, "/World/TablePickOverview")
    camera.CreateHorizontalApertureAttr(20.96)
    camera.CreateVerticalApertureAttr(13.10)
    camera.CreateFocalLengthAttr(26.)
    camera.CreateClippingRangeAttr(Gf.Vec2f(.01, 10.))
    view = Gf.Matrix4d().SetLookAt(Gf.Vec3d(.012, -1.175, 1.60),
                                   Gf.Vec3d(.205, -.335, .91), Gf.Vec3d(0, 0, 1))
    camera.AddTransformOp().Set(view.GetInverse())
    viewport.camera_path = str(camera.GetPath())
    viewport.display_options = 0


def plan(c, stage, start=toy.START, shift=toy.SHIFT):
    from sim_ros2.low_compare import ORIGIN

    q, pivot = right.check_start(c, stage)
    ik = Motion(c.guard, c.limits, q, pivot)
    pos, rot, _ = ik.tool(0, q)
    park_xyz = [-.030, -.338, 1.020] if TABLE_PICK else [.325, -.390, c.guard.table+.065]
    np.testing.assert_allclose(pos, park_xyz, atol=1e-5)
    np.testing.assert_allclose(rot.apply([0, 0, 1]), [0, 0, -1], atol=1e-5)
    prev = c.buffered()
    gap = float(prev[0,6])
    tips = right.metal_tips(stage)
    # Follow the head's roll. Pitch toward the feet to keep the wrist
    # away from the singularity at the far end of the transfer.
    target = (toy.REST_ROTATION * Rotation.from_euler("y", -24., degrees=True)
              * Rotation.from_matrix(np.diag([1., -1., -1.])))
    grasp = toy.REST_ROTATION.apply([toy.OFFSET, 0., toy.GRASP_Z])
    first = start + grasp[:2]
    last = first + shift
    low = c.guard.table + toy.REST_HEIGHT + grasp[2]
    high = low + (.085 if TABLE_PICK else .100)
    closed = toy.GRASP_GAP
    path = []

    def append(label, new, w):
        nonlocal prev, q
        pt = np.array([[*new,w]])
        if np.any(abs(new-prev[0,:6]) > c.speed[0]*sim.CONTROL_PERIOD):
            raise sim.ClearanceError("Simulation joint rate exceeded in "+label)
        c.guard.segment(prev, pt, label)
        path.append((label, pt))
        prev, q = pt, new

    def ease(u):
        return u**3*(10-15*u+6*u*u)

    def leg(label, n, xy, z, opening, angle):
        nonlocal pos, rot, gap
        interp = Slerp([0,1], Rotation.concatenate([rot, angle]))
        end = np.r_[xy,z]
        for j in range(1,n+1):
            t = ease(j/n)
            w = gap+t*(opening-gap)
            r = interp(t)
            # Compensate the four-bar linkage at each opening. The IK model
            # uses a fixed open pivot, while both actual finger tips extend.
            frames = c.guard.forward(c.guard.angles(np.array([[*q,w]])))[0]
            local = np.linalg.solve(frames[7],np.r_[right.midpoint(frames,tips),1.])
            xyz = pos+t*(end-pos) + r.apply((pivot-local)[:3])
            append(label, ik.solve(0,q,xyz,r), w)
        pos, rot, gap = end, angle, opening

    opened = gap
    # Hold the start for one second while the plush settles.
    park = q.copy()
    for _ in range(sim.CONTROL_HZ):
        append("settle", park, opened)
    if TABLE_PICK:
        # Align over the head. Leave room for the R43 linkage near link 2
        # at the far end by carrying 85 mm above the pickup height.
        leg("approach", 60, first, high, opened, target)
    else:
        # The original flat-pick starts at the destination, so use a
        # checked joint-space arc to keep the wrist clear of link 3.
        pos, rot = np.r_[first, high], target
        above = ik.solve(0, ORIGIN, pos, rot)
        steps = 6 * sim.CONTROL_HZ
        for j in range(1, steps+1):
            append("approach", park + ease(j/steps)*(above-park), opened)
    # Narrow the empty jaws during descent so the downhill finger stays
    # higher. Keep 10 mm of opening beyond the uncompressed head width.
    ready = toy.HEAD + .010
    leg("descend", 54, first, low, ready, target)
    leg("close", 40, first, low, closed, target)
    if MEASURED:
        from sim_ros2.measured_pick import transfer
        return transfer(c, stage, path, shift)
    leg("grip", 12, first, low, closed, target)
    leg("lift", 54, first, high, closed, target)
    leg("carry", 176 if TABLE_PICK else 120, last, high, closed, target)
    leg("lower", 54, last, low, closed, target)
    leg("open", 40, last, low, ready, target)
    leg("retreat", 54, last, high, opened, target)
    leg("rest", 16, last, high, opened, target)
    return path


def export_plan(out, ctrl, path, tips):
    """Save only the checked simulation commands, in order of issue."""
    points = []
    for i, (label, pt) in enumerate(path, 1):
        frames = ctrl.guard.forward(ctrl.guard.angles(pt))[0]
        tip = right.midpoint(frames, tips)
        points.append(dict(issue_ms=round(i * sim.CONTROL_PERIOD * 1000), phase=label,
                           joints_deg=pt[0, :6].tolist(), gap_mm=pt[0, 6]*1000,
                           tip_world_mm=(tip*1000).tolist()))
    data = dict(simulation_only=True, session=ctrl.session, arm="right",
                control_hz=sim.CONTROL_HZ, points=points)
    (out/"flat-path.json").write_text(json.dumps(data, allow_nan=False, indent=2))


def finish_video(folder, count):
    """Flush the viewport's asynchronous PNG writes after physics stops."""
    import subprocess
    frames = [folder/f"{i:04}.png" for i in range(count)]
    pending = set(frames)
    for _ in range(300):
        for path in tuple(pending):
            if path.exists() and path.stat().st_size > 12:
                with path.open("rb") as f:
                    f.seek(-8, 2)
                    if f.read(4) == b"IEND":
                        pending.remove(path)
        if not pending:
            break
        sim.app.update()
        time.sleep(.01)
    if pending:
        raise RuntimeError(f"Missing {len(pending)} viewport frames")
    subprocess.run(["/usr/bin/ffmpeg", "-nostdin", "-loglevel", "error", "-framerate",
                    str(sim.CONTROL_HZ), "-i", str(folder/"%04d.png"), "-c:v", "libx264",
                    "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    str(folder.parent/"flat-pick.mp4")], check=True,
                   env={**os.environ, "LD_LIBRARY_PATH": ""})
    for path in frames:
        path.unlink()
    folder.rmdir()


def run(ctrl, context, timeline, loop, *, out, recorder=None):
    stage = context.get_stage()
    ctrl.mode = "flat-pick"
    start_xy, shift = layout(recorder)
    path = plan(ctrl, stage, start_xy, shift)
    tips = right.metal_tips(stage)
    arm = ctrl.arms[0]
    parked = arm.view.get_link_transforms()[0, arm.links]
    pad_frames = parked[[9, 11]]
    metal = pad_frames[:, :3] + Rotation.from_quat(pad_frames[:, 3:]).apply(tips[:, :3])
    axis = Rotation.from_quat(parked[7, 3:]).apply([0., 0., 1.])
    tilt = float(np.degrees(np.arccos(np.clip(-axis[2], -1., 1.))))
    if tilt > .25:
        raise sim.ClearanceError("Parked gripper is not vertical")

    def active_phase():
        # The controller buffers one interval before driving the first point.
        return path[max(ctrl.control_points-1, 0)][0]

    def check_contact(arm, part, collider):
        phase = active_phase()
        if (not collider.endswith("/PadContact") or not arm.endswith(("LeftPad", "RightPad"))
                or part not in toy.LINKS[:2]
                or phase not in ("close", "grip", "lift", "carry", "lower", "open")):
            raise sim.ClearanceError(f"Unexpected {phase} contact {collider} / {part}")

    obj = right.ToyFeedback(ctrl, check_contact)
    filling = toy.Filling(obj)
    loop.pick, loop.skin = obj, toy.Cover(stage, obj, ctrl.guard.table, 1/sim.RENDER_HZ)
    origin = np.r_[start_xy, ctrl.guard.table+toy.REST_HEIGHT]
    shift_mm = np.r_[shift*1000, 0.]
    log = []

    def feedback(label):
        pose = obj.body.get_root_transforms()[0]
        compression = obj.compression()
        if not np.isfinite(np.r_[pose,compression]).all() or abs(np.linalg.norm(pose[3:])-1)>.001:
            raise sim.ClearanceError("Invalid plush feedback")
        delta = (pose[:3]-origin)*1000
        both = ctrl.physics_steps-obj.both_last <= 4
        table = ctrl.physics_steps-obj.table_tick <= 4
        attitude = Rotation.from_quat(pose[3:])
        angle_error = np.degrees((attitude * toy.REST_ROTATION.inv()).magnitude())
        if label in ("approach", "descend") and (np.linalg.norm(delta)>2 or angle_error>2 or not table):
            raise sim.ClearanceError("Incorrect starting pose")
        if label == "carry" and (table or delta[2]<80 or angle_error>5):
            raise sim.ClearanceError("Incomplete lift or excessive rotation")
        if label == "open" and not table:
            raise sim.ClearanceError("No support at release")
        if label in ("retreat", "rest") and (not table or ctrl.physics_steps-max(obj.seen)<=4
                or np.linalg.norm(delta-shift_mm)>5 or angle_error>2):
            raise sim.ClearanceError("Unstable release or placement outside tolerance")
        if label == "rest" and np.max(abs(compression[:2])) > .0002:
            raise sim.ClearanceError("Head contact surfaces failed to recover")
        return dict(phase=label, delta_mm=delta.tolist(), contacts=bool(both),
                    rotvec_deg=(attitude * toy.REST_ROTATION.inv()).as_rotvec(degrees=True).tolist(),
                    table=bool(table), compression_mm=(compression*1000).tolist(),
                    back_recovery=float(loop.skin.free),
                    roll_deg=attitude.as_euler("xyz", degrees=True)[0],
                    orientation_error_deg=angle_error)

    def goals():
        k = ctrl.control_points
        label, pt = path[k]
        ctrl.pico = feedback(label)
        if not log or label != log[-1]["phase"]:
            print("FLAT", k, label, np.round(ctrl.pico["delta_mm"], 2),
                  "roll", round(ctrl.pico["roll_deg"], 2), "grasp", ctrl.pico["contacts"],
                  "table", ctrl.pico["table"], flush=True)
        if label == "lift" and (not ctrl.pico["contacts"] or obj.both_last-obj.both_start < 24):
            raise sim.ClearanceError("No stable two-finger contact during "+label)
        log.append(ctrl.pico)
        ctrl.guard.tracking(ctrl.measured,pt)
        ctrl.goal[0] = pt[0,:6]
        return (pt[0,6],)

    def step(dt):
        if obj.error:
            raise obj.error
        filling.step(dt)
        if active_phase() in ("lift", "carry", "lower") and ctrl.physics_steps-obj.both_last > 4:
            raise sim.ClearanceError("Lost two-finger contact")
        ctrl.step(goals)
        if ctrl.physics_steps % sim.STEPS_PER_POINT == 0:
            if not np.allclose(ctrl.buffered(), path[ctrl.control_points-1][1], atol=1e-10, rtol=0):
                raise sim.ClearanceError("Received command differs from preflight")

    loop.input_step = step
    preview = os.getenv("CGXI_PREVIEW") == "1"
    video = os.getenv("CGXI_VIDEO") == "1"
    update_camera = recorder.update_camera if recorder is not None else None
    if not sim.CHECK or preview or video:
        from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport
        vp = get_active_viewport()
        vp.updates_enabled = True
        if TABLE_PICK:
            table_camera(stage, vp)
        else:
            update_camera = side_camera(stage, vp)
    if video:
        (out/"frames").mkdir()
        timeline.pause()
        for _ in range(30):
            sim.app.update()
        timeline.play()
    captures = {}
    if preview:
        phases = [label for label, _ in path]
        captures = {10:"start", phases.index("close"):"profile", phases.index("lift")-2:"grip",
                    (phases.index("carry")+phases.index("lower"))//2:"carry", len(path)-1:"placed"}
        if MEASURED:
            captures[phases.index("lift")+59] = "probe"
    def capture(name):
        import asyncio
        timeline.pause()
        for _ in range(20):
            sim.app.update()
        dest = out/(name+".png")
        done = asyncio.ensure_future(capture_viewport_to_file(vp, file_path=str(dest)).wait_for_result())
        for _ in range(240):
            sim.app.update()
            if done.done() and dest.exists() and dest.read_bytes()[-8:-4] == b"IEND":
                done.result()
                break
        else:
            raise RuntimeError("Frame capture failed")
        timeline.play()
    try:
        if recorder is not None:
            recorder.begin(out, len(path))
        while ctrl.control_points < len(path):
            if not sim.app.is_running():
                return
            start = time.monotonic()
            previous = ctrl.control_points
            if recorder is not None:
                recorder.render_tick(ctrl, obj)
            loop.update()
            if update_camera:
                update_camera()
            if video and ctrl.control_points != previous:
                capture_viewport_to_file(vp, file_path=str(out/"frames"/f"{previous:04}.png"))
            if ctrl.control_points in captures:
                capture(captures.pop(ctrl.control_points))
            if not sim.CHECK:
                time.sleep(max(0.,1/sim.RENDER_HZ-(time.monotonic()-start)))
        right.verify_links(ctrl, stage)
        if obj.error:
            raise obj.error
        ctrl.refresh_feedback()
        final = feedback("rest")
        error = np.linalg.norm(np.array(final["delta_mm"])-shift_mm)
        if (ctrl.bus.tick != len(path) or ctrl.physics_steps != len(path)*sim.STEPS_PER_POINT
                or loop.frames*sim.STEPS_PER_FRAME != ctrl.physics_steps or captures):
            raise sim.ClearanceError("Incomplete simulation")
        export_plan(out, ctrl, path, tips)
        if video:
            timeline.pause()
            finish_video(out/"frames", len(path))
        squeeze = np.maximum([row["compression_mm"][:2] for row in log], 0.).sum(axis=1)
        carry = [i for i, row in enumerate(log) if row["phase"] == "carry"]
        release = next(i for i, row in enumerate(log) if row["phase"] == "open")
        recovery = np.flatnonzero(squeeze[release:] > .05 * squeeze[release])
        if not len(recovery) or recovery[-1] == len(log)-release-1:
            raise sim.ClearanceError("No measurable compression and recovery")
        deformation = dict(head_peak_mm=float(squeeze.max()),
                           head_carry_mean_mm=float(squeeze[carry].mean()),
                           head_release_mm=float(squeeze[release]),
                           opening_to_95_percent_s=(int(recovery[-1])+1)*sim.CONTROL_PERIOD,
                           head_residual_mm=float(squeeze[-1]))
        result = dict(simulation_only=True, session=ctrl.session, points=len(path),
                      park_tip_mm=(metal.mean(axis=0)*1000).tolist(), park_tilt_deg=tilt,
                      grasp_local_mm=[toy.OFFSET*1000, 0., toy.GRASP_Z*1000],
                      grasp_gap_mm=toy.GRASP_GAP*1000,
                      deformation=deformation, view="table_overview" if TABLE_PICK else "gripper_side",
                      seconds=ctrl.elapsed, physics_steps=ctrl.physics_steps, frames=loop.frames,
                      start_mm=(origin*1000).tolist(), target_mm=(origin*1000+shift_mm).tolist(),
                      start_roll_deg=log[0]["roll_deg"], plan="flat-path.json",
                      min_table_mm=float(ctrl.minimum[0]*1000),placement_error_mm=error,
                      lift_mm=max(d["delta_mm"][2] for d in log),final=final)
        if TABLE_PICK:
            result.update(paper_center_mm=[*np.round(1000*np.array(table_layout.GOAL), 3),
                                           ctrl.guard.table*1000],
                          final_mm=(origin*1000+final["delta_mm"]).tolist(),
                          carry_min_lift_mm=min(log[i]["delta_mm"][2] for i in carry),
                          carry_both_fingers=all(log[i]["contacts"] for i in carry))
        if MEASURED:
            from sim_ros2.measured_pick import report
            report(out, result, log, toy)
        (out/"flat-pick.json").write_text(json.dumps(result,indent=2))
        if recorder is not None:
            recorder.finish(ctrl, obj, result)
        print("FLAT_OK",json.dumps(result),flush=True)
        if not sim.CHECK and not preview and not video:
            timeline.pause()
            while sim.app.is_running():
                sim.app.update()
                time.sleep(.025)
    finally:
        obj.events = None
        loop.input_step = loop.pick = loop.ctrl = None
