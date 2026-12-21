"""Right PICO controller for the calibrated C6 and its simulated AG-105."""
import json
import math
import os
from pathlib import Path
import time

import numpy as np

import g6_live as sim
from sim_ros2.pico_input import Clutch, FrameReader, SIDES, STALE_NS, TrackingBreak, right_clip, validate
from sim_ros2.pico_motion import JointTargetLimit, Motion, view_heading
from sim_ros2.pico_smoothing import PoseSmoother
from sim_ros2.pico_metrics import comparison
from sim_ros2.pico_right import (GRIP_VIEW, HIGH_VIEW, READY_ROTATION, READY_TIP,
                                 ToyFeedback, check_start, verify_links)

OUT = Path(os.environ["CGXI_ROS_OUTPUT"])


class Session:
    def __init__(self, ctrl, stage, out):
        self.ctrl = ctrl
        self.out = out
        self.hands = [Clutch()]
        expected, offset = check_start(ctrl, stage)
        self.frame = None
        self.input_hold = None
        self.combined = os.getenv("PICO_SIM_COMBINED") == "1"
        self.use_heading = (os.getenv("PICO_IK") == "rmpflow" or
                          (os.getenv("PICO_IK") in ("placo", "servo") and bool(os.getenv("PICO_SIM_START"))))
        self.fixed_jaw = self.use_heading and (not self.combined or os.getenv("PICO_SIM_FIXED_JAW") == "1")
        self.index = 0
        self.clip = None
        self.origin = None
        self.stream = None
        self.ctrl.mode = "pico"
        if sim.CHECK or "PICO_CLIP" in os.environ:
            path = Path(os.environ["PICO_CLIP"])
            rows = [json.loads(x) for x in path.read_text().splitlines()]
            self.clip = right_clip(rows, keep_heading=self.use_heading, simulation=True)
            self.origin = self.clip[0][1]
            views = path.with_suffix(".view.jsonl")
            self.headings = (dict(json.loads(s) for s in views.read_text().splitlines())
                             if views.exists() else None)
        else:
            self.stream = (out/"buttons.jsonl").open("x+b", buffering=0)
            (out/"sim.input").touch()
            if self.use_heading:
                (out/"head.input").touch()
            self.reader = FrameReader()
        self.endpoint = os.getenv("PICO_IK") == "endpoint-input"
        self.official = os.getenv("PICO_IK") in ("placo", "servo", "rmpflow")
        self.smoother = (PoseSmoother() if self.official and
                         os.getenv("PICO_SIM_SMOOTH") == "1" else None)
        self.filtered_pose = None
        if self.official:
            from sim_ros2.official.teleop import Teleop
            self.motion = Teleop(ctrl, expected, offset, os.environ["PICO_IK"], out)
        elif self.endpoint:
            from sim_ros2.endpoint_input import EndpointMotion
            self.motion = EndpointMotion(ctrl.guard, ctrl.limits, expected, offset)
        else:
            self.motion = Motion(ctrl.guard, ctrl.limits, expected, offset)
        # Seed the approach from the recorded joint turns, including J4.
        start = ctrl.buffered()
        self.start = start[0, :6].copy()
        # Keep the longer directional sweeps clear of the elbow and the toy.
        tip = np.array([.030, -.550, 1.045]) if os.getenv("PICO_DIRECTIONS") else READY_TIP
        self.ready = (self.start.copy() if self.endpoint or self.official else
                      self.motion.solve(0, self.start, tip, READY_ROTATION))
        target = start.copy()
        target[0, :6] = self.ready
        ctrl.guard.tracking(ctrl.measured, target)
        ctrl.guard.segment(start, target, "C6 approach")
        self.motion.home[0] = self.motion.tool(0, self.ready)[:2]
        # Smoothstep's peak slope is 1.5. Stay below every joint rate limit.
        self.points = max(3*sim.CONTROL_HZ, math.ceil(np.max(
            1.5*abs(self.ready-self.start)/(ctrl.speed[0]*sim.CONTROL_PERIOD))))
        self.warm_steps = (self.points+2)*sim.STEPS_PER_POINT

    def grip_heading(self):
        # Headless replay has no viewport. Legacy clips used the workcell axes.
        if self.use_heading and len(self.frame) == 7 and self.frame[6] is not None:
            return self.frame[6]
        if self.endpoint:
            return 0.
        stamp = self.frame[1]
        if self.clip is not None:
            return 0. if self.headings is None else self.headings[stamp]
        from omni.kit.viewport.utility import get_active_viewport
        heading = view_heading(get_active_viewport().transform)
        with (self.out/"buttons.view.jsonl").open("a") as log:
            print(json.dumps([stamp, heading], allow_nan=False), file=log)
        return heading

    def hold(self, i):
        # Discard the unfinished interpolation, including the paired jaw target.
        if self.smoother is not None:
            self.smoother.reset()
            self.filtered_pose = None
        ctrl = self.ctrl
        ctrl.start[i] = ctrl.end[i] = ctrl.goal[i] = ctrl.sent[i]
        ctrl.gap_segments[i] = None
        self.motion.release(i)

    def hold_input(self, reason):
        if self.input_hold is not None:
            return
        # Preserve clutch state, including the initial and joint-limit release
        # requirements. Only the relative pose and pending interpolation expire.
        for i in range(len(self.hands)):
            self.hold(i)
        self.input_hold = reason
        print("PICO_INPUT_HOLD", self.index, reason, flush=True)

    def consume(self, row):
        try:
            validate(row, self.frame, live=self.clip is None)
        except TrackingBreak as exc:
            self.hold_input(str(exc))
            # Keep the discontinuous sample for validation, never as a goal.
            self.index += 1
            self.frame = row
            for i, hand in enumerate(self.hands):
                if row[3+i*2] <= .30:
                    hand.update(row[3+i*2], row[4+i*2], self.ctrl.sent_gaps[i]*1000)
            return
        if self.input_hold is not None:
            # hold() cleared the anchor and filter. The first continuous pose
            # therefore has zero translation and rotation relative to the arm.
            self.input_hold = None
            print("PICO_INPUT_READY", self.index, flush=True)
        self.index += 1
        self.frame = row
        for i, hand in enumerate(self.hands):
            hand.update(row[3+i*2], row[4+i*2], self.ctrl.sent_gaps[i]*1000)
            if self.fixed_jaw and hand.mode == "MATCH":
                hand.mode = "FOLLOW"
            if len(row) in (6, 7):
                if hand.mode in ("MATCH", "FOLLOW"):
                    if self.smoother is not None:
                        self.filtered_pose = self.smoother.update(row[1], row[5+i])
                    if self.motion.anchors[i] is None:
                        self.grip_stamp = row[1]
                        self.motion.grip(i, row[5+i], self.ctrl.sent[i], self.grip_heading())
                elif self.motion.anchors[i] is not None:
                    self.hold(i)
            if hand.mode != "FOLLOW":
                # Cancel unfinished interpolation at the last applied drive target.
                self.ctrl.gap_segments[i] = None

    def poll(self):
        if self.clip is not None:
            end = self.origin + round((self.ctrl.physics_steps-self.warm_steps+1)*sim.PHYSICS_DT*1e9)
            while self.index < len(self.clip) and self.clip[self.index][1] <= end:
                self.consume(self.clip[self.index])
            if self.frame and end-self.frame[1] >= STALE_NS:
                self.hold_input("PICO frame expired")
            return
        for failure in (OUT/"receiver.fatal", self.out/"receiver.error"):
            if failure.exists():
                raise ValueError(failure.read_text() or "PICO input fault")
        for row in self.reader.feed(self.stream.read(65536)):
            if not 0 <= time.monotonic_ns()-row[0] < STALE_NS:
                self.hold_input("Queued PICO frame expired")
                self.index += 1
                continue
            self.consume(row)
        if self.frame and not 0 <= time.monotonic_ns()-self.frame[0] < STALE_NS:
            self.hold_input("PICO frame expired")

    def goals(self):
        ctrl = self.ctrl
        if ctrl.physics_steps <= self.warm_steps:
            t = min(1., (ctrl.control_points+1)/self.points)
            ctrl.goal[0] = self.start + (self.ready-self.start)*t*t*(3.-2.*t)
            ctrl.pico = dict(index=0, frame=None, modes=["PREPARE"])
            return (None,)
        previous = ctrl.buffered()
        desired = previous.copy()
        planned = previous.copy()
        targets = []
        for i, hand in enumerate(self.hands):
            # In combined mode the trigger catches up to the held opening
            # independently. Arm control starts at the side-grip edge.
            arm_active = hand.mode == "FOLLOW" or (self.combined and hand.mode == "MATCH")
            if self.motion.anchors[i] is not None and (not self.official or arm_active):
                try:
                    desired[i,:6], planned[i,:6] = self.motion.plan(
                        i, self.filtered_pose if self.smoother is not None else self.frame[5+i],
                        previous[i,:6], ctrl.speed[i], sim.CONTROL_PERIOD)
                except JointTargetLimit as exc:
                    # Reject this entire input pair. The hold still goes through
                    # the normal sweep, ROS exchange and per-step feedback checks.
                    self.hold(i)
                    hand.require_regrip(exc.joint)
                    previous[i] = desired[i] = planned[i] = ctrl.buffered()[i]
                    print("PICO_LIMIT_HOLD", ctrl.physics_steps, exc, flush=True)
            if not self.input_hold and hand.mode == "FOLLOW" and not self.fixed_jaw:
                desired[i, 6] = hand.request_mm/1000
                planned[i, 6] = hand.target_mm(previous[i, 6]*1000, sim.CONTROL_PERIOD)/1000
                targets.append(planned[i, 6])
            else:
                targets.append(None)
        ctrl.guard.tracking(ctrl.measured, desired)
        ctrl.guard.segment(previous, desired, "PICO right request")
        ctrl.guard.tracking(ctrl.measured, planned)
        ctrl.guard.segment(previous, planned, "PICO right step")
        ctrl.goal[:] = planned[:, :6]
        ctrl.pico = dict(index=self.index, frame=self.frame,
                         modes=["HOLD" if self.input_hold else h.mode for h in self.hands],
                         limit_joint=self.hands[0].limit_joint,
                         toy=self.toy.status(ctrl),
                         desired_deg=desired[:, :6].tolist(),
                         desired_mm=(desired[:, 6]*1000).tolist())
        if self.smoother is not None:
            ctrl.pico["filtered_pose"] = self.filtered_pose
        if self.combined and self.motion.anchors[0] is not None:
            ctrl.pico["tracking"] = comparison(
                self.motion.anchors[0], self.frame[5], self.motion.display_target,
                self.motion.tool(0, ctrl.actual[0]), self.grip_stamp)
        return targets

    def step(self, dt):
        if self.toy.error is not None:
            raise self.toy.error
        if self.ctrl.physics_steps == self.warm_steps:
            self.toy.verify_start(self.ctrl.guard.table)
        if self.ctrl.physics_steps >= self.warm_steps:
            self.poll()
        self.ctrl.step(self.goals)


def run(ctrl, context, timeline, loop, *, out):
    session = Session(ctrl, context.get_stage(), out)
    session.toy = loop.pick = ToyFeedback(ctrl)
    # Reuse the common trajectory callback and the original per-physics-step checks.
    loop.input_step = session.step
    try:
        if sim.CHECK:
            seconds = (session.clip[-1][1]-session.origin)/1e9
            steps = session.warm_steps + math.ceil(seconds*sim.CONTROL_HZ)*sim.STEPS_PER_POINT
            for _ in range(steps//sim.STEPS_PER_FRAME):
                loop.update()
            if (ctrl.physics_steps != ctrl.control_points*sim.STEPS_PER_POINT
                    or session.index != len(session.clip) or ctrl.bus.tick != ctrl.control_points):
                raise RuntimeError("Incomplete PICO simulation")
            verify_links(ctrl, context.get_stage())
            print("PICO_REPLAY_OK", session.index, ctrl.control_points, ctrl.physics_steps,
                  (ctrl.minimum*1000).tolist(), flush=True)
        else:
            if session.clip is not None:
                from sim_ros2.pico_replay import playback
                return playback(session, context, timeline, loop)
            return live(session, context, timeline, loop)
    finally:
        if session.official:
            session.motion.worker.close()
        session.toy.events = None
        if session.stream:
            (session.out/"ended").touch()
            session.stream.close()
        loop.input_step = None
        loop.pick = None
        loop.ctrl = None


def live(session, context, timeline, loop):
    import omni.ui as ui
    ctrl = session.ctrl
    stage = context.get_stage()
    out = session.out
    requested = None
    cameras = {
        # Keep both close views centred on the pick.
        "Grip": GRIP_VIEW,
        "High": HIGH_VIEW,
        "Workcell": ([1.30, -2.05, 1.64], [.18, -.18, 1.12]),
    }

    if session.use_heading:
        focus = session.motion.home[0][0] + np.array([0., 0., .12])
        cameras["Grip"] = ((focus + [.21, -.82, .30]).tolist(), focus.tolist())
        cameras["High"] = ((focus + [.02, -.25, .84]).tolist(), focus.tolist())
    if session.endpoint:
        cameras["Grip"] = ([.04, -1.48, 1.32], [.04, -.28, 1.04])
        cameras["High"] = ([.04, -.57, 2.18], [.04, -.30, .88])

    def view(name):
        if name not in cameras:
            sim.select_view(name)
            return
        from isaacsim.core.utils.viewports import set_camera_view
        from omni.kit.viewport.utility import get_active_viewport
        viewport = get_active_viewport()
        viewport.camera_path = "/OmniverseKit_Persp"
        set_camera_view(*cameras[name], viewport_api=viewport)

    def reset():
        nonlocal requested
        if requested is None and reset_button.enabled:
            requested = "reset"
            reset_button.enabled = False
            status.text = "Resetting simulation..."
            hint.text = "Release the side grip before taking control again."

    def finish():
        nonlocal requested
        requested = "end"
        panel.visible = False

    view("Grip")
    panel = ui.Window("CGXi  |  PICO 4 Ultra  |  Right C6", width=436, height=310,
                      position_x=1425, position_y=160, raster_policy=ui.RasterPolicy.NEVER)
    with panel.frame:
        with ui.VStack(spacing=6, height=0):
            status = ui.Label("SIM ONLY   |   Moving to ready pose", height=24,
                              style={"color": 0xffdfd070, "font_size": 17})
            contact = ui.Label("Checking toy...", height=29, style={"font_size": 19})
            labels = [ui.Label(side.upper(), height=38) for side in SIDES]
            if session.endpoint:
                travel = ui.Label("Hand 0.0 mm    Target 0.0 mm", height=24,
                                  style={"color": 0xffdfd070, "font_size": 17})
            ui.Label(f"{session.motion.name.upper()}   |   Move {session.motion.settings.translation}%   |   Turn {session.motion.settings.rotation}%   |   20 Hz"
                     if session.official else "Position only   |   50%   |   Wrist auto   |   Trigger closes" if session.endpoint
                     else "Hold side grip to move and rotate. Trigger closes jaws.", height=18)
            ui.Label("Smoothing ON   |   J1 anchor   |   J5 damping x10"
                     if session.smoother is not None and os.getenv("PICO_SIM_COMBINED") == "1"
                     else "Release side grip to hold pose and jaw opening.", height=18)
            hint = ui.Label("Arm only. Hold right grip to move. Trigger ignored." if session.fixed_jaw
                            else "Hold right grip to move. Squeeze trigger to close, release to open." if session.combined
                            else "Open start. Release trigger, then hold right side grip." if session.endpoint
                            else "Closed start. Hold right grip, then squeeze trigger fully.",
                            height=30, word_wrap=True)
            with ui.HStack(height=29, spacing=4):
                for name in (*cameras, "Right wrist", "Overhead"):
                    ui.Button(name, clicked_fn=lambda v=name: view(v))
            with ui.HStack(height=32, spacing=6):
                reset_button = ui.Button("Reset", clicked_fn=reset, enabled=False,
                                         style={"background_color": 0xff756027})
                ui.Button("End session", clicked_fn=finish)

    try:
        # Discard controller reports throughout the checked approach.
        while loop.frames < 180 or ctrl.physics_steps < session.warm_steps + sim.STEPS_PER_POINT:
            if not sim.app.is_running() or not panel.visible or not timeline.is_playing():
                return
            loop.update()
        verify_links(ctrl, stage)
        status.text = "SIM ONLY   |   Waiting for right controller"
        reset_button.enabled = True
        (out/"sim.ready").touch()
        print("PICO_SIM_READY", flush=True)
        deadline = next_ui = time.monotonic()
        while (sim.app.is_running() and panel.visible and timeline.is_playing()
               and context.get_stage() == stage and requested is None):
            time.sleep(max(0., deadline-time.monotonic()))
            deadline = max(deadline+1./sim.RENDER_HZ, time.monotonic())
            loop.update()
            if loop.frames == 240 and os.environ.get("CGXI_PREVIEW") == "1":
                import omni.kit.renderer_capture as capture
                capture.acquire_renderer_capture_interface().capture_next_frame_swapchain(
                    str(out/"pico.png"))
            if (OUT/"stop.request").exists():
                finish()
                break
            if time.monotonic() < next_ui or not timeline.is_playing() or requested:
                continue
            next_ui = time.monotonic()+.05
            if session.frame:
                status.text = ("SIM ONLY   |   Endpoint   |   PICO connected" if session.endpoint
                               else "SIM ONLY   |   Right C6   |   PICO connected")
                hand = session.hands[0]
                mode = hand.mode
                if session.input_hold:
                    status.text = "SIM ONLY   |   Tracking interrupted   |   Holding"
                    hint.text = "Keep holding to resume here when tracking returns."
                elif hand.limit_joint is not None:
                    status.text = f"SIM ONLY   |   J{hand.limit_joint} LIMIT   |   Holding"
                    hint.text = ("Release the side grip. Arm and jaws are holding." if mode == "RELEASE"
                                 else "Grip again to resume here. Move away from the limit.")
                elif mode == "RELEASE":
                    hint.text = "Release the right side grip, then hold it to begin."
                elif mode == "MATCH":
                    prefix = "Arm following. " if session.combined else ""
                    hint.text = f"{prefix}Match trigger at {(145-1000*ctrl.sent_gaps[0])/144.95:.0%} to control jaws."
                elif session.fixed_jaw:
                    hint.text = "Hold right grip to move and turn. Jaw fixed. Trigger ignored."
                elif session.combined:
                    hint.text = "Hold right grip to move. Squeeze trigger to close, release to open."
                else:
                    hint.text = "FOLLOW = arm and jaws active. HOLD = fixed."
            state = ctrl.pico["toy"]
            count = state["pads"]
            caption = ("NO CONTACT", "ONE SIDE", "BOTH TOUCHING", "LIFTED")
            colors = (0xffd3cabb, 0xff65cafa, 0xff7eeaff, 0xff83e494)
            key = 3 if state["lifted"] else count
            contact.text = f"Pads {count}/2   |   {caption[key]}   |   Rise {state['rise_mm']:.0f} mm"
            contact.style = {"color": colors[key], "font_size": 19}
            for i, h in enumerate(session.hands):
                mm = ctrl.read_arm(ctrl.arms[i])["gap_mm"]
                p, r, _ = session.motion.tool(i, ctrl.sent[i])
                home, neutral = session.motion.home[i]
                anchor = session.motion.anchors[i]
                if session.endpoint and anchor is not None and session.frame:
                    hand_mm = np.linalg.norm(session.motion.axes @ np.subtract(
                        session.frame[5][:3],anchor[0][:3]))*1000
                    travel.text = f"Hand {hand_mm:.1f} mm    Target {hand_mm*session.motion.gain:.1f} mm"
                elif session.endpoint:
                    travel.text = "Hand --    Target --    Hold side grip"
                move = np.linalg.norm(p-home)*1000
                turn = np.rad2deg((r*neutral.inv()).magnitude())
                mode = "HOLD" if session.input_hold else ("ARM / MATCH" if h.mode == "MATCH" else h.mode)
                labels[i].text = (f"{SIDES[i].upper()}    {mode}    Grip {h.grip:.0%}    Trigger {h.trigger:.0%}\n"
                                  f"Move {move:.1f} mm    Turn {turn:.1f} deg    Jaw {mm:.1f} mm")
    except Exception:
        if not ctrl.blocked:
            raise
        # Never accept a click from the same render frame as a fault. A new
        # explicit click may discard this locked world and start a new one.
        requested = None
        status.text = "STOPPED   |   Reset for a new simulation"
        hint.text = ctrl.blocked[:100]
        contact.text = "Motion locked"
        reset_button.enabled = True
        (out/"blocked").write_text(ctrl.blocked)
        while (sim.app.is_running() and panel.visible and requested is None
               and context.get_stage() == stage and not (OUT/"stop.request").exists()):
            if timeline.is_playing():
                timeline.pause()
            sim.app.update()
            time.sleep(.03)
        if requested != "reset":
            raise
    finally:
        panel.destroy()
    if requested == "reset" and context.get_stage() == stage:
        return "reset"
