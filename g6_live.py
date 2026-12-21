"""Isaac Sim 5.1 dual G6 control. Launch with run_g6_live.sh."""
import json
import math
import os
from pathlib import Path
import sys
import time
import uuid

from g6_joints import COMMAND, NAMES, SIDES, STATE, validate_degrees, write_json

# All rates are per simulation second. Both arms and jaws use the same clock.
CONTROL_HZ = 20
MAX_CONTROL_HZ = 30
PHYSICS_HZ = 240
RENDER_HZ = 60
GRIP_PERCENT = 20
if not 0 < CONTROL_HZ <= MAX_CONTROL_HZ:
    raise ValueError(f"Waypoint rate must be between 1 and {MAX_CONTROL_HZ} Hz")
if PHYSICS_HZ % CONTROL_HZ or PHYSICS_HZ % RENDER_HZ:
    raise ValueError("Physics steps must evenly divide each waypoint and frame interval")
CONTROL_PERIOD = 1.0 / CONTROL_HZ
PHYSICS_DT = 1.0 / PHYSICS_HZ
STEPS_PER_POINT = PHYSICS_HZ // CONTROL_HZ
STEPS_PER_FRAME = PHYSICS_HZ // RENDER_HZ

ACTION = sys.argv.pop(1)
CHECK = ACTION.endswith("check") or ACTION == "vla-rollout"
CAMERA_CHECK = ACTION == "camera-check"
VLA = ACTION in ("vla-check", "vla-rollout")
PICO = ACTION in ("pico-live", "pico-check")
PLUSH = VLA or ACTION.startswith("plush-")
HANDOFF = PLUSH or CAMERA_CHECK or ACTION.startswith("handoff-")
PICK = HANDOFF or ACTION.startswith("pick-")
SCENE = Path(__file__).with_name(
    "CGXi_YellowToy_Plush.usda" if PLUSH or PICO else
    "CGXi_YellowToy_Handoff.usd" if HANDOFF else
    "CGXi_MilkFrog_IsaacSim.usd" if PICK else "CGXi_Dual_G6_IsaacSim.usd")
if PICO and os.getenv("PICO_IK") == "flat-pick":
    SCENE = SCENE.parent / "sim_ros2/flat_d455.usda"

from isaacsim import SimulationApp

app = SimulationApp({
    "headless": CHECK, "disable_viewport_updates": CHECK and not CAMERA_CHECK,
    "width": 1440, "height": 900, "window_width": 1920, "window_height": 1160,
    "active_gpu": 0, "multi_gpu": False, "anti_aliasing": 0 if CHECK else 1,
    "extra_args": ["--/app/extensions/registryEnabled=false", "--/app/enableTelemetry=false",
                   "--/app/runLoops/main/rateLimitEnabled=false"] + (
                   ["--/app/hydraEngine/waitIdle=true",
                    "--/app/updateOrder/checkForHydraRenderComplete=1000"]
                   if VLA or (PICO and "CGXI_FLAT_CASE" in os.environ) else []),
})
import numpy as np
import omni.physics.tensors
import omni.physx
import omni.timeline
import omni.usd
from g6_clearance import (BODIES, JOINTS, JAW_RADIUS, PAIR_MARGIN, TABLE_MARGIN,
                          ClearanceError, Workcell, jaw_angle, motor_gap, next_point, policy_point)
from workcell_cameras import CAMERAS, select_view


def configure_timing(stage, timeline):
    import carb
    from pxr import PhysxSchema, Usd, UsdPhysics

    scenes = [p for p in stage.Traverse() if p.IsA(UsdPhysics.Scene)]
    if len(scenes) != 1:
        raise RuntimeError(f"Expected one physics scene, found {len(scenes)}")
    with Usd.EditContext(stage, stage.GetSessionLayer()):
        scene = PhysxSchema.PhysxSceneAPI.Apply(scenes[0])
        # The controller reads/writes NumPy tensors at every substep. For two
        # arms, CPU dynamics avoids four GPU synchronization rounds per frame.
        scene.CreateEnableGPUDynamicsAttr().Set(False)
        scene.CreateBroadphaseTypeAttr().Set("MBP")
        scene.CreateTimeStepsPerSecondAttr().Set(PHYSICS_HZ)
        timeline.set_time_codes_per_second(RENDER_HZ)
    timeline.set_target_framerate(RENDER_HZ)
    timeline.set_play_every_frame(True)
    carb.settings.get_settings().set_int("/persistent/simulation/minFrameRate", RENDER_HZ)
    print("G6_RATES", CONTROL_HZ, "Hz waypoints,", PHYSICS_HZ, "Hz physics,",
          RENDER_HZ, "Hz frames,", STEPS_PER_POINT, "steps per point, GPU dynamics",
          scene.GetEnableGPUDynamicsAttr().Get(), flush=True)


class Arm:
    def __init__(self, physics, side):
        from r43.links import Linkage

        self.linkage = Linkage(omni.usd.get_context().get_stage(), f"/World/{side.title()}Arm")
        self.view = physics.create_articulation_view(f"/World/{side.title()}Arm/root_joint")
        if self.view.count != 1:
            raise RuntimeError(f"{side} G6 not found")
        names = self.view.get_metatype(0).dof_names
        self.index = [names.index(name) for name in NAMES]
        self.motors = [names.index(f"AG105_{jaw}Drive") for jaw in ("Left", "Right")]
        self.feedback_index = self.index + [names.index(j) for j in JOINTS[8:]]
        paths = self.view.link_paths[0]
        self.links = [paths.index(f"/World/{side.title()}Arm/{name}") for name in BODIES]
        self.indices = np.array([0], dtype=np.uint32)
        self.last_gap = None
        tool = omni.usd.get_context().get_stage().GetPrimAtPath(
            f"/World/{side.title()}Arm/LB80_ToolSide/AG105_145")
        minimum = max(20, tool.GetAttribute("ag105:minForcePercent").Get())
        maximum = tool.GetAttribute("ag105:maxForcePercent").Get()
        if type(GRIP_PERCENT) is not int or not minimum <= GRIP_PERCENT <= maximum:
            raise ValueError(f"AG-105 force setting must be an integer in [{minimum}, {maximum}] %")
        self.force_per_jaw = GRIP_PERCENT * tool.GetAttribute("ag105:ratedForcePerJawN").Get()/100.
        self.limits = np.rad2deg(self.view.get_dof_limits()[0, self.index]).round(2).tolist()
        joint_speed = np.rad2deg(self.view.get_dof_max_velocities()[0, self.index])
        self.speed = joint_speed if PICO else np.minimum(joint_speed, 38.0)
        print("G6_JOINTS", side, names, self.limits, flush=True)

    def actual(self):
        return np.rad2deg(self.view.get_dof_positions()[0, self.index]).astype(float)

    def drive(self, degrees, gap=None):
        # Write one tensor per arm. Keep existing jaw targets during manual motion.
        targets = self.view.get_dof_position_targets().copy()
        targets[0, self.index] = np.deg2rad(degrees)
        if gap is not None and gap != self.last_gap:
            lateral = gap / 2 - .0085
            targets[0, self.motors] = jaw_angle(gap)
            caps = self.view.get_dof_max_forces().copy()
            caps[0, self.motors] = self.force_per_jaw * math.sqrt(JAW_RADIUS**2 - lateral**2)
            self.view.set_dof_max_forces(caps, self.indices)
        self.last_gap = gap
        self.view.set_dof_position_targets(targets, self.indices)

    def freeze(self):
        # Simulation only. Cancel the prior drives and momentum before Kit
        # processes the remaining substeps of the current render frame.
        pos = self.view.get_dof_positions().copy()
        self.view.set_dof_velocities(np.zeros_like(pos), self.indices)
        if np.isfinite(pos).all():
            self.view.set_dof_position_targets(pos, self.indices)


class Controller:
    sides = SIDES

    def __init__(self, guard=None):
        self.plush = PLUSH
        self.physics = omni.physics.tensors.create_simulation_view("numpy")
        self.arms = [Arm(self.physics, side) for side in self.sides]
        self.guard = guard if guard is not None else Workcell(omni.usd.get_context().get_stage())
        if self.guard.sides != tuple(side.title() for side in self.sides):
            raise ClearanceError("Controller and workcell arms differ")
        self.blocked = None
        self.check_manual = False
        self.limits = np.asarray([a.limits for a in self.arms])
        self.sent_gaps = np.array([motor_gap(a.view.get_dof_position_targets()[0, a.motors])
                                   for a in self.arms])
        self.minimum = np.full(len(self.arms), np.inf)
        self.session = uuid.uuid4().hex
        self.actual = np.stack([arm.actual() for arm in self.arms])
        self.sent = self.actual.copy()
        self.goal = self.sent.copy()
        self.start = self.sent.copy()
        self.end = self.sent.copy()
        self.gap_segments = [None] * len(self.arms)
        self.speed = np.stack([arm.speed for arm in self.arms])
        if not np.isfinite(self.speed).all() or (self.speed <= 0).any():
            raise ClearanceError("Missing or invalid drive velocity limits")
        self.mode = "hold"
        self.phase = 0.
        self.elapsed = 0.
        self.physics_steps = 0
        self.physics_dt = PHYSICS_DT
        self.control_points = 0
        self.refresh_feedback()

    def refresh_feedback(self):
        self.measured = np.stack([a.view.get_dof_positions()[0, a.feedback_index] for a in self.arms])
        if not np.isfinite(self.measured).all():
            raise ClearanceError("Non-finite joint feedback")
        self.actual[:] = np.rad2deg(self.measured[:, :6])
        links = np.stack([a.view.get_link_transforms()[0, a.links] for a in self.arms])
        self.clearance = np.array(self.guard.feedback(links, STEPS_PER_FRAME)[:len(self.arms)])
        self.minimum = np.minimum(self.minimum, self.clearance)

    def block(self, error):
        if self.blocked is not None:
            return
        self.blocked = str(error)
        self.mode = "blocked"
        label = "previous min table / arms mm" if len(self.arms) == 2 else "previous min table mm"
        print("G6_BLOCKED", self.physics_steps, self.blocked, label,
              (self.minimum*1000).round(2), flush=True)
        for arm in self.arms:
            try:
                arm.freeze()
            except Exception as exc:
                print("G6_FREEZE_ERROR", exc, flush=True)

    def buffered(self):
        gaps = [g if seg is None else seg[1] for g, seg in zip(self.sent_gaps, self.gap_segments)]
        return np.column_stack((self.end, gaps))

    def preview_policy(self, chunk):
        """Check a whole known action block before its first point is consumed."""
        previous = self.buffered()
        for i, action in enumerate(chunk):
            goal = policy_point(action, self.limits)
            point = next_point(previous, goal, self.speed * CONTROL_PERIOD)
            self.guard.segment(previous, point, f"policy block point {i+1}")
            previous = point

    def change(self, mode, targets=None):
        if self.blocked is not None:
            raise ClearanceError(self.blocked)
        targets = targets or {}
        if mode not in ("home", "hold", "demo", "manual") or bool(targets) != (mode == "manual"):
            raise ValueError("Invalid control mode")
        for side, angles in targets.items():
            validate_degrees(angles, self.arms[SIDES.index(side)].limits)
        if mode == "hold":
            self.sent[:] = self.actual
            self.goal[:] = self.actual
        elif mode == "home":
            self.goal.fill(0)
        elif mode == "demo":
            self.phase = 0.
        else:
            if self.mode in ("demo", "pick"):
                self.goal[:] = self.sent
            for side, angles in targets.items():
                self.goal[SIDES.index(side)] = angles
        if mode != self.mode or mode == "hold":
            self.start[:] = self.end[:] = self.sent
            self.gap_segments = [None] * len(self.arms)
        self.mode = mode
        self.check_manual = mode in ("manual", "home")

    def step(self, trajectory=None):
        if self.blocked is not None:
            raise ClearanceError(self.blocked)
        self.physics_steps += 1
        self.elapsed = self.physics_steps * PHYSICS_DT
        offset = self.physics_steps % STEPS_PER_POINT
        if offset == 0:
            self.sample_point(trajectory)

        # Buffer one interval for live input, holding the initial pose until point 1.
        alpha = offset / STEPS_PER_POINT
        command = self.start + alpha * (self.end - self.start)
        if CHECK:
            assert (np.abs(command - self.sent) <= self.speed * PHYSICS_DT + 1e-7).all()
        gaps = np.array([gap if seg is None else seg[0] + alpha * (seg[1] - seg[0])
                         for gap, seg in zip(self.sent_gaps, self.gap_segments)])
        # Both arms must pass before either arm's target tensor is changed.
        point = np.column_stack((command, gaps))
        self.guard.tracking(self.measured, point)
        self.sent[:] = command
        self.sent_gaps[:] = gaps
        for arm, target, gap, segment in zip(self.arms, self.sent, gaps, self.gap_segments):
            arm.drive(target, None if segment is None else gap)

    def sample_point(self, trajectory):
        gaps = (None,) * len(self.arms)
        if trajectory is not None:
            gaps = trajectory()
        elif self.mode == "demo":
            self.phase = (self.phase + CONTROL_PERIOD * math.tau / 10.) % math.tau
            wave = math.sin(self.phase)
            lift = (1. - math.cos(2 * self.phase)) / 2
            self.goal[0] = [12*wave, -19*wave, 27*wave, -8*wave, 8*lift, 26*wave]
            self.goal[1] = -self.goal[0]
        limit = self.speed * CONTROL_PERIOD
        if (len(gaps) != len(self.arms) or not np.isfinite(self.goal).all()
                or (self.goal < self.limits[..., 0]).any() or (self.goal > self.limits[..., 1]).any()):
            raise ClearanceError("Invalid synchronized goal")
        previous = self.buffered()
        target = np.column_stack((self.goal, [self.sent_gaps[i] if gap is None else gap
                                             for i, gap in enumerate(gaps)]))
        point = next_point(previous, target, limit)
        self.guard.segment(previous, point, f"{self.mode} point {self.control_points + 1}")
        if self.check_manual:
            cursor = point
            while (abs(cursor[:, :6] - target[:, :6]) > 1e-8).any():
                nxt = next_point(cursor, target, limit)
                self.guard.segment(cursor, nxt, self.mode)
                cursor = nxt
            self.check_manual = False
        self.start[:] = previous[:, :6]
        self.end[:] = point[:, :6]
        self.gap_segments = [None if gap is None else (previous[i, 6], gap)
                             for i, gap in enumerate(gaps)]
        self.control_points += 1

    def save_feedback(self, frames):
        state = {"mode": self.mode, "updated": time.monotonic(), "session": self.session,
                 "control_hz": CONTROL_HZ, "control_points": self.control_points,
                 "max_control_hz": MAX_CONTROL_HZ, "physics_hz": PHYSICS_HZ,
                 "physics_steps": self.physics_steps, "render_hz": RENDER_HZ, "frames": frames,
                 "simulation_time": self.elapsed,
                 "clearance_mm": dict(zip(("table", "arms"), (1000*self.clearance).tolist())),
                 "required_mm": {"table": 1000*TABLE_MARGIN, "arms": 1000*PAIR_MARGIN}}
        for i, side in enumerate(SIDES):
            state[side] = {"limits": self.arms[i].limits, "target": self.goal[i].tolist(),
                           "actual": self.actual[i].tolist()}
        write_json(STATE, state)

    def poll(self):
        if not COMMAND.is_file():
            return
        pending = COMMAND.with_suffix(".pending")
        COMMAND.replace(pending)
        try:
            cmd = json.loads(pending.read_text(encoding="utf-8"))
            if cmd["session"] == self.session and 0 <= time.monotonic() - cmd["created"] < 2:
                self.change(cmd["mode"], cmd["targets"])
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
            print("G6_REJECTED", error, flush=True)
        finally:
            pending.unlink()


class PhysicsLoop:
    """Use the same per-step control path in the viewport and headless tests."""
    def __init__(self, ctrl):
        self.ctrl = ctrl
        self.input_step = None
        self.pick = None
        self.skin = None
        if PLUSH or (PICO and os.getenv("PICO_IK") != "flat-pick"):
            from plush import PlushSkin
            self.skin = PlushSkin(omni.usd.get_context().get_stage())
        self.error = None
        self.frames = 0
        self.seconds = 0.

    def before_step(self, dt):
        if self.ctrl is None or self.error is not None:
            return
        try:
            if not math.isclose(dt, PHYSICS_DT, rel_tol=1e-6):
                raise RuntimeError(f"PhysX step {dt} s, expected {PHYSICS_DT} s")
            self.seconds += dt
            self.ctrl.refresh_feedback()
            if self.input_step is not None:
                self.input_step(PHYSICS_DT)
            elif self.ctrl.mode == "pick":
                self.pick.step(PHYSICS_DT)
            else:
                self.ctrl.step()
        except Exception as exc:
            # Kit catches exceptions inside callbacks. Propagate after app.update().
            self.error = exc
            self.ctrl.block(exc)

    def update(self):
        before = self.seconds
        app.update()
        if self.error is not None:
            omni.timeline.get_timeline_interface().pause()
            raise self.error
        if self.seconds > before:
            self.frames += 1
            if self.ctrl and app.is_running():
                for arm in self.ctrl.arms:
                    arm.linkage.update(arm.view.get_dof_positions()[0, arm.feedback_index[6:]])
            if self.skin and self.pick and self.ctrl and app.is_running():
                self.skin.update(self.pick.compression())
        if CHECK:
            assert math.isclose(self.seconds - before, 1. / RENDER_HZ, rel_tol=1e-6), (
                "Unexpected physics steps per frame", (self.seconds - before) * PHYSICS_HZ)


def verify(ctrl, loop):
    def advance(count):
        readings = []
        for _ in range(count):
            loop.update()
            readings.append(ctrl.actual.copy())
        return np.stack(readings)

    def gripper_targets(arm):
        return np.delete(arm.view.get_dof_position_targets()[0], arm.index)

    before = [gripper_targets(a) for a in ctrl.arms]
    ctrl.change("demo")
    q = advance(600)
    print("G6_RANGE_DEG", np.ptp(q, axis=0).round(2), flush=True)
    assert (np.ptp(q, axis=0) > 4).all()
    ctrl.change("home")
    advance(120)
    for side in SIDES:
        ctrl.change("manual", {side: [6, -12, 17, -5, 3, 11]})
        q = advance(180)
        error = np.abs(ctrl.goal - q[-20:]).max()
        print("G6_STEP", side, "feedback", q[-1].round(3), "max error", error, flush=True)
        assert error < 1.0
        ctrl.change("home")
        advance(120)
    assert np.max(np.abs(ctrl.actual)) < .25
    for arm, initial in zip(ctrl.arms, before):
        np.testing.assert_allclose(gripper_targets(arm), initial, atol=1e-6)
    print("G6_VERIFIED", flush=True)


def verify_interlock(ctrl, loop):
    """Headless only. Reject a simulated unsafe block and a manual path before motion."""
    start = ctrl.actual.copy()
    commands = np.zeros((20, 14))
    commands[:, [6, 13]] = 145.
    commands[:, 7:9] = [30, 30]
    try:
        ctrl.preview_policy(commands)
    except ClearanceError as exc:
        assert "vs table" in str(exc), exc
    else:
        raise AssertionError("Unsafe policy preview was accepted")
    ctrl.change("manual", {"left": [0, -90, 0, 0, 0, 0]})
    before = ctrl.control_points
    try:
        for _ in range(STEPS_PER_POINT // STEPS_PER_FRAME + 1):
            loop.update()
    except ClearanceError as exc:
        assert "vs Right/" in str(exc), exc
    else:
        raise AssertionError("Unsafe manual path was accepted")
    assert ctrl.control_points == before and ctrl.mode == "blocked"
    assert np.max(abs(ctrl.actual - start)) < .25
    try:
        ctrl.change("demo")
    except ClearanceError:
        print("G6_INTERLOCK_VERIFIED", flush=True)
    else:
        raise AssertionError("A rejected run resumed")


class Panel:
    def __init__(self, ctrl):
        import omni.ui as ui

        self.ctrl = ctrl
        self.refreshing = False
        self.fields = []
        self.pick_display = None
        self.replay = False
        self.window = ui.Window("CGXi  |  G6 Joint Control", width=402, height=485 if PICK else 453,
                                position_x=1390, position_y=125, raster_policy=ui.RasterPolicy.NEVER)
        accent = {"color": 0xffdfd070, "font_size": 15}
        with self.window.frame:
            with ui.VStack(spacing=6, height=0):
                with ui.HStack(height=29, spacing=4):
                    for label, mode in (("Demo", "demo"), ("Hold", "hold"), ("Home", "home")):
                        ui.Button(label, clicked_fn=lambda m=mode: self.action(m))
                with ui.HStack(height=29, spacing=4):
                    if PICK:
                        ui.Button("Replay handoff" if HANDOFF else "Replay pick", clicked_fn=self.replay_pick)
                    for name in ("Wide", "Close up"):
                        ui.Button(name, clicked_fn=lambda n=name: select_view(n, frog=PICK and not HANDOFF))
                with ui.HStack(height=29, spacing=4):
                    for name in CAMERAS:
                        ui.Button(name, clicked_fn=lambda n=name: select_view(n))
                self.status = ui.Label("", height=20, style=accent)
                with ui.HStack(height=18, spacing=4):
                    ui.Spacer(width=25)
                    for side in SIDES:
                        ui.Label(side.upper() + "    /    deg", alignment=ui.Alignment.CENTER)
                with ui.HStack(height=16, spacing=4):
                    ui.Spacer(width=25)
                    for _ in SIDES:
                        ui.Label("Target", alignment=ui.Alignment.CENTER)
                        ui.Label("Actual", alignment=ui.Alignment.CENTER)
                for j in range(6):
                    with ui.HStack(height=25, spacing=4):
                        ui.Label(f"J{j + 1}", width=25)
                        for a, arm in enumerate(ctrl.arms):
                            lo, hi = arm.limits[j]
                            field = ui.FloatDrag(min=lo, max=hi, step=.2, format="%.2f")
                            field.model.add_value_changed_fn(
                                lambda m, a=a, j=j: self.edit(a, j, m.as_float))
                            actual = ui.Label("", alignment=ui.Alignment.CENTER, style=accent)
                            self.fields.append((a, j, field, actual))
                ui.Label("Drag a target to take manual control.", height=18)
                ui.Label(f"Sim  |  {CONTROL_HZ} Hz points  |  {PHYSICS_HZ} Hz physics  |  {RENDER_HZ} Hz display", height=18)
        self.refresh()

    def replay_pick(self):
        self.replay = True

    def action(self, mode):
        self.ctrl.change(mode)
        self.refresh()

    def edit(self, a, j, value):
        if self.refreshing or not math.isfinite(value):
            return
        angles = self.ctrl.goal[a].tolist()
        angles[j] = float(np.clip(value, *self.ctrl.arms[a].limits[j]))
        self.ctrl.change("manual", {SIDES[a]: angles})

    def refresh(self, message=None):
        self.refreshing = True
        try:
            if not message and self.ctrl.mode == "pick" and self.pick_display:
                display = self.pick_display
                if PLUSH:
                    head, belly = np.maximum(display.pick.compression(), 0.).reshape(2, 2).sum(axis=1)*1000
                    message = (f"PLUSH {GRIP_PERCENT}%  /  {display.pick.phase.upper()}  /  "
                               f"Compression  H {head:.1f}  B {belly:.1f} mm")
                else:
                    title = "HANDOFF" if HANDOFF else "MILK FROG"
                    message = f"{title}    /    {display.pick.phase.upper()}    /    {max(0.,display.last_height):.0f} mm lift"
            self.status.text = message or f"PLAYING     /     {self.ctrl.mode.upper()}"
            for a, j, field, actual in self.fields:
                target = float(self.ctrl.goal[a, j])
                if abs(field.model.as_float - target) > .001:
                    field.model.set_value(target)
                actual.text = f"{self.ctrl.actual[a, j]:.2f}"
        finally:
            self.refreshing = False


def live(ctrl, context, timeline, loop):
    stage = context.get_stage()
    # Only choose a view at launch. Replay and motion never override the viewer.
    select_view("Wide")
    ctrl.change("demo")
    panel = Panel(ctrl)
    if PICK:
        if HANDOFF:
            from handoff import HandoffDisplay as PickDisplay
        else:
            from frog_pick import PickDisplay
        frame_dir = "plush_frames" if PLUSH else "handoff_frames" if HANDOFF else "frames"
        record = STATE.parent / frame_dir if os.getenv("CGXI_RECORD_PICK") == "1" else None
        panel.pick_display = PickDisplay(ctrl, record)
        loop.pick = panel.pick_display.pick
    next_write = 0.
    preview = os.environ.get("CGXI_PREVIEW") == "1"
    print("G6_PANEL_READY", flush=True)
    next_frame = time.monotonic()
    try:
        while app.is_running():
            # Pace against absolute deadlines so UI work and sleep jitter do
            # not accumulate. Drop overdue deadlines after a stall or a replay.
            now = time.monotonic()
            if now < next_frame:
                time.sleep(next_frame - now)
            next_frame = max(now, next_frame + 1. / RENDER_HZ)
            loop.update()
            if not app.is_running() or context.get_stage() != stage:
                break
            if panel.replay:
                panel.replay = False
                panel.pick_display.close()
                loop.ctrl = loop.pick = None
                timeline.stop()
                for _ in range(5):
                    app.update()
                timeline.play()
                ctrl = None
                continue
            if not timeline.is_playing():
                if timeline.is_stopped():
                    STATE.unlink(missing_ok=True)
                    loop.ctrl = loop.pick = None
                    ctrl = None
                panel.refresh("PAUSED     /     Press Play to resume")
                continue
            if ctrl is None:
                for _ in range(5):
                    app.update()
                ctrl = Controller()
                panel.ctrl = ctrl
                loop.ctrl = ctrl
                loop.frames = 0
                loop.seconds = 0.
                if PICK:
                    panel.pick_display.close()
                    panel.pick_display = PickDisplay(ctrl)
                    loop.pick = panel.pick_display.pick
            if preview and ctrl.elapsed >= 2.0:
                import omni.kit.renderer_capture as capture
                capture.acquire_renderer_capture_interface().capture_next_frame_swapchain(
                    str(STATE.with_name("preview.png")))
                preview = False
            ctrl.poll()
            if ctrl.mode == "pick":
                panel.pick_display.refresh()
            if time.monotonic() >= next_write:
                ctrl.save_feedback(loop.frames)
                panel.refresh()
                next_write = time.monotonic() + .1
    finally:
        loop.ctrl = loop.pick = None
        if panel.pick_display:
            panel.pick_display.close()
        STATE.unlink(missing_ok=True)


def main(session=None, prepare_stage=None):
    context = omni.usd.get_context()
    if not context.open_stage(str(SCENE)):
        raise RuntimeError(f"Could not open {SCENE}")
    guard = prepare_stage(context.get_stage()) if prepare_stage is not None else None
    timeline = omni.timeline.get_timeline_interface()
    if PICK or PICO:
        import carb
        carb.settings.get_settings().set_bool("/physics/disableContactProcessing", False)
    timeline.set_end_time(86400.)
    configure_timing(context.get_stage(), timeline)
    if VLA:
        from vla.collect import collect
        collect(sys.modules[__name__], context.get_stage(), timeline)
        return
    timeline.play()
    for _ in range(12):
        app.update()
    ctrl = Controller(guard=guard) if guard is not None else Controller()
    loop = PhysicsLoop(ctrl)
    subscription = omni.physx.get_physx_interface().subscribe_physics_on_step_events(
        loop.before_step, pre_step=True, order=0)
    try:
        if session is not None:
            result = session(ctrl, context, timeline, loop)
            if not CHECK:
                return result
        elif CAMERA_CHECK:
            from workcell_cameras import check_views
            check_views(app, loop, timeline, STATE.parent.parent / "check" / "cameras")
        elif CHECK:
            if HANDOFF:
                from handoff import test
                test(ctrl, loop)
            elif PICK:
                from frog_pick import test
                test(ctrl, loop)
            else:
                verify(ctrl, loop)
            assert ctrl.physics_steps == loop.frames * STEPS_PER_FRAME
            assert ctrl.control_points == ctrl.physics_steps // STEPS_PER_POINT
            assert math.isclose(loop.seconds, ctrl.elapsed, rel_tol=1e-6)
            print("G6_MIN_CLEARANCE_MM table / arms", (1000*ctrl.minimum).round(2), flush=True)
            print(f"CONTROL_VERIFIED {ctrl.control_points} points / {loop.seconds:.2f} s = "
                  f"{ctrl.control_points / loop.seconds:.2f} Hz, "
                  f"{ctrl.physics_steps} steps at {ctrl.physics_steps / loop.seconds:.2f} Hz, "
                  f"{loop.frames} frames at {loop.frames / loop.seconds:.2f} Hz", flush=True)
            if ACTION == "check":
                verify_interlock(ctrl, loop)
        else:
            live(ctrl, context, timeline, loop)
    finally:
        subscription = None
    if CHECK:
        timeline.stop()
        app.update()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        raise
    finally:
        app.close()
