"""Right C6 teleoperation. All internal coordinates are degrees and metres."""
from dataclasses import dataclass
from math import cos, radians, sin, sqrt

import numpy as np
from scipy.spatial.transform import Rotation

from clearance import pose_issues, read_pose
from g6_clearance import ClearanceError
from sim_ros2.pico_input import Clutch, STALE_NS, validate
from sim_ros2.pico_smoothing import PoseSmoother
from sim_ros2.pico_motion import BASIS, Motion
from sim_ros2.pico_right import metal_tips, midpoint
from pico_settings import Settings
from trial import vector

PERIOD = Settings().period
Q_TOL = .015
AT_TARGET_COUNTS = 3


def require(ok, reason):
    if not ok:
        raise ClearanceError(reason)


class Gap:
    """Use the same AG-105 curve as the calibrated USD, including endpoint clamps."""
    def __init__(self, stage):
        prim = stage.GetPrimAtPath("/World/RightArm/LB80_ToolSide/AG105_145")
        keys = ("positionQuadratic", "positionLinear", "positionOffset",
                "minOpeningMm", "maxOpeningMm")
        values = [prim.GetAttribute("ag105:"+k).Get() for k in keys]
        require(np.allclose(values, [.012, 5.1, 3.21, .05, 145.]), "unexpected jaw curve")
        self.a, self.b, self.c, self.low, self.high = values

    def mm(self, value):
        require(type(value) is int and 0 <= value <= 1000, "invalid jaw register")
        width = (sqrt(self.b**2+4*self.a*(value-self.c))-self.b)/(2*self.a)
        return min(self.high, max(self.low, width))

    def register(self, width):
        require(self.low <= width <= self.high, "invalid jaw request")
        if width <= self.low+1e-8:
            return 0
        return round(self.a*width**2+self.b*width+self.c)


@dataclass(frozen=True)
class Request:
    kind: str
    joints: tuple
    jaw: int

    def point(self, curve):
        return np.array([[*self.joints, curve.mm(self.jaw)/1000.]])


class Controls:
    """Consume every button edge, including a release between two planning ticks."""
    def __init__(self, curve):
        self.curve = curve
        self.clutch = Clutch()
        self.last = self.anchor = None
        self.heading = 0.
        self.turn = np.zeros(3)
        self.released = False
        self.epoch = 0
        self.offset_ns = None
        self.smoother = None
        self.pose = None

    def feed(self, rows, now_ns, held_mm, busy, *, cycle_input=False):
        for row in rows:
            validate(row, self.last, live=True, check_interval=not cycle_input,
                     check_motion_jump=False)
            lag = row[0] - row[1]
            if self.offset_ns is None:
                self.offset_ns = lag
            # Catch delayed batches even if their host arrival timestamps are new.
            self.offset_ns = min(self.offset_ns, lag)
            require(now_ns >= row[0], "future PICO sample")
            if not cycle_input:
                require(now_ns-row[0] < STALE_NS and
                        lag-self.offset_ns < STALE_NS, "delayed PICO sample")
            self.last = row
            grip, trigger = row[3:5]
            old = self.clutch.mode
            if grip <= .30:
                self.released |= old in ("MATCH", "FOLLOW")
                self.anchor = None
            if busy and self.released:
                self.clutch.require_regrip(None)
                continue
            self.clutch.update(grip, trigger, held_mm)
            # The side grip anchors both arm and jaw control immediately.
            if self.clutch.mode == "MATCH":
                self.clutch.mode = "FOLLOW"
            if old != self.clutch.mode:
                self.epoch += 1
            if self.clutch.mode == "FOLLOW" and old != "FOLLOW":
                # Six-field recordings predate head tracking. New C6 reports
                # carry a horizontal alignment sampled on the grip edge.
                heading = row[6] if len(row) == 7 else 0.
                if heading is None:
                    self.clutch.require_regrip(None)
                    print("WAIT_HEAD   Enable Head tracking, face the table and regrip.", flush=True)
                    continue
                self.heading = heading
                self.anchor = row[5]
                self.turn = np.zeros(3)
                if self.smoother is not None:
                    self.smoother.reset()
            if self.anchor is not None and self.clutch.mode == "FOLLOW":
                # Process each device timestamp once. Keep raw controls and
                # frame time for the grip, trigger, diagnostics and freshness.
                self.pose = (self.smoother.update(row[1], row[5])
                             if self.smoother is not None else row[5])
                # Track the nearest branch of the rotation vector on every XR
                # sample. Crossing 180 degrees must not reverse the 5% target.
                rot = Rotation.from_quat(self.pose[3:]) * Rotation.from_quat(self.anchor[3:]).inv()
                v = rot.as_rotvec()
                angle = np.linalg.norm(v)
                if angle > 1e-12:
                    axis = v/angle
                    v += 2*np.pi*round((self.turn@axis-angle)/(2*np.pi))*axis
                self.turn = v
        if not cycle_input:
            require(self.last is not None and 0 <= now_ns-self.last[0] < STALE_NS,
                    "missing or stale PICO input")


class Guard:
    TCP_ANGLE_DEG = .10
    MOVING_TCP_ANGLE_DEG = TCP_ANGLE_DEG

    def __init__(self, stage, record, status, *, grasp=False, manual_recovery=False):
        self.manual_recovery = grasp and manual_recovery
        issues = pose_issues(record, live=True, allow_held=grasp, allow_drop=self.manual_recovery)
        require(not issues, ", ".join(issues))
        require(status["model"] == "C6" and status["cabinet"] == 0 and status["lua"] == 1
                and status["mode"] == 103 and status["moving"] == status["queue"] == 0
                and 1 <= status["speed"] <= 100 and not any(record["offset"])
                and status["bus"] == record["gripper_bus"][1], "cabinet not ready")
        self.status = status
        self.curve = Gap(stage)
        self.models, self.origin, _ = read_pose(stage, record, allow_held=grasp, allow_drop=self.manual_recovery)
        self.actual = self.origin.copy()
        self.jaw = record["gripper"][1]["0x0202"]
        self.grasp = grasp
        self.dropped = record["gripper"][1]["0x0201"] == 3
        self.settings = Settings()
        self.held_at = self.jaw if record["gripper"][1]["0x0201"] == 2 else None
        self.release_epoch = None
        self.opening = False
        self.release_transition = False
        require(abs(self.width-self.curve.mm(self.jaw)) < 1e-5, "jaw model disagreement")
        limits = np.array(status["limits"], float)
        require(limits.shape == (2, 6, 3) and np.isfinite(limits).all() and
                (limits[:, :, 0] > 0).all(), "invalid joint limits")
        self.low = limits[:, :, 1].max(0)
        self.high = limits[:, :, 2].min(0)
        self.joint_rate = limits[:, :, 0].min(0)
        model = self.models[0]
        closed = self.origin.copy()
        closed[0, 6] = .00005
        links = model.forward(model.angles(closed))[0]
        pivot = np.linalg.solve(links[7], np.r_[midpoint(links, metal_tips(stage)), 1.])
        self.motion = Motion(model, np.stack([self.low, self.high], axis=1)[None],
                             self.origin[0, :6], pivot)
        self.start = self.motion.tool(0, self.origin[0, :6])[:2]
        self.controls = Controls(self.curve)
        self.candidate = self.submitted = None
        self.command_reg = None
        self.last_goal = self.origin.copy()
        self.jaw_since = None
        self.rmpflow = None
        self.fixed_jaw = False
        self.feedback_time = None
        self.velocity = np.zeros(6)

    def enable_rmpflow(self, log, *, teleop=False):
        """Share PICO joint tuning with Isaac. Pose-only calls keep their original policy."""
        from sim_ros2.official.adapter import Planner
        require(self.settings.hz == 20 and (teleop or not self.grasp) and self.rmpflow is None,
                "RMPflow requires 20 Hz and a compatible control mode")
        worker = Planner("rmpflow", self.motion, self.low, self.high, self.joint_rate,
                         log, simulation=False, combined=teleop)
        try:
            # A limit-avoidance policy can move even with a stationary target.
            q = self.actual[0, :6]
            neutral = worker.plan(q, self.motion.tool(0, q)[:2], q, velocity=np.zeros(6))
            require(np.max(abs(neutral-q)) <= Q_TOL, "RMPflow neutral drift at initial pose")
        except BaseException:
            worker.close()
            raise
        self.rmpflow = worker
        self.fixed_jaw = not teleop
        if teleop:
            self.controls.smoother = PoseSmoother()

    @property
    def width(self):
        return float(self.actual[0, 6]*1000)

    def limits(self, q):
        require(np.all(q >= self.low) and np.all(q <= self.high),
                "normal/reduced joint limits")

    def tcp(self, point):
        m = self.models[0]
        t = np.linalg.solve(m.pre[0, 0], m.forward(m.angles(point))[0, 6])
        return np.r_[t[:3, 3]*1000, Rotation.from_matrix(t[:3, :3]).as_rotvec(degrees=True)]

    def feedback(self, row, *, running, stopping=False):
        """Validate a fresh sample and report whether the measured arm has settled."""
        self.candidate = None
        require(self.submitted is None, "unresolved cabinet write")
        require(row["bus"] == self.status["bus"], "gripper bus changed")
        idle = row["mode"] == 103 and row["moving"] == 0
        require(not (running and row["mode"] == 103), "cabinet left passthrough (mode 103)")
        require(row["moving"] in (0, 1) and (idle or
                (running and row["mode"] in (100, 107, 108, 109, 110)) or
                (stopping and row["mode"] in (100, 103, 105, 108))), "unexpected cabinet motion or mode")
        require(0 < row["speed"] <= 100, "invalid cabinet speed")
        g = row["gripper"]
        require(set(g) == {"0x0200", "0x0201", "0x0202"} and
                all(type(v) is int for v in g.values()) and g["0x0200"] == 1,
                "gripper not ready")
        state = g["0x0201"]
        require(state != 3 or self.manual_recovery, "gripper object dropped")
        require(state in (0, 1, 2, 3), "invalid gripper state")
        reg = g["0x0202"]
        width = self.curve.mm(reg)
        shadow = row["jaw_command"]
        self.curve.mm(shadow)
        if self.command_reg is None:
            if self.held_at is not None:
                require(state == 2 and shadow <= reg, "initial grasp changed")
            else:
                require(abs(shadow-self.jaw) <= AT_TARGET_COUNTS, "initial jaw target differs from feedback")
            self.command_reg = shadow
        require(shadow == self.command_reg, "cabinet jaw target changed")
        q = vector(row["q_deg"])
        pt = np.array([[*q, width/1000]])
        self.limits(q)
        expected = self.tcp(pt)
        tcp = vector(row["tcp_mm_deg"])
        delta = (Rotation.from_rotvec(expected[3:], degrees=True) *
                 Rotation.from_rotvec(tcp[3:], degrees=True).inv())
        position_mm = np.linalg.norm(tcp[:3]-expected[:3])
        angle_deg = np.degrees(delta.magnitude())
        angle_limit = self.MOVING_TCP_ANGLE_DEG if running and row["moving"] else self.TCP_ANGLE_DEG
        if not (position_mm <= .5 and angle_deg <= angle_limit):
            raise ClearanceError("TCP disagrees with calibrated DH "
                                 f"(position={position_mm:.5f}/0.5 mm, angle={angle_deg:.5f}/{angle_limit:.2f} deg)")
        self.jaw_feedback(state, reg)
        if not running and not stopping:
            require(np.max(abs(q-self.last_goal[0, :6])) <= Q_TOL, "idle joint drift")
        settled = idle and np.max(abs(q-self.actual[0, :6])) <= Q_TOL
        if self.rmpflow is not None:
            self.velocity.fill(0.)
            measured = row.get("replay_time", row.get("arm_received", row["received"]))
            if running and self.feedback_time is not None:
                elapsed = measured - self.feedback_time
                require(elapsed > 0., "invalid encoder interval")
                self.velocity[:] = (q-self.actual[0, :6])/elapsed
            self.feedback_time = measured
        self.actual, self.jaw = pt, reg
        return settled

    def jaw_feedback(self, state, reg):
        pending = self.jaw_since is not None
        if state == 3:
            # State 3 can stay latched until the next manual open. Do not
            # replay a close, or cancel an already acknowledged open.
            require(self.manual_recovery, "gripper object dropped")
            if not self.dropped:
                self.dropped = True
                self.held_at = None
                self.release_transition = False
                if not self.opening:
                    self.jaw_since = None
            return
        if self.dropped and pending and self.opening and state in (0, 1):
            self.dropped = False
            if state == 0:
                self.release_transition = True
                return
        if state == 2:
            require(self.grasp, "unexpected gripper contact")
            if self.held_at is not None:
                # A compliant object can compress or rebound while state 2
                # persists. Track the measured gap without commanding a correction.
                self.held_at = reg
                return
            require(pending and not self.opening and self.command_reg <= reg <= self.jaw+1,
                    "unexpected gripper contact")
            self.held_at = reg
            self.release_epoch = self.jaw_since = None
            return
        if self.held_at is not None:
            require(pending and self.opening, "lost grasp without release")
            self.held_at = None
            # After contact, the first moving sample can still include
            # compression. Allow one more change before enforcing direction.
            if state == 0:
                self.release_transition = True
                return
        if pending:
            if self.release_transition:
                # Repeated positions are common on the 100 ms RS485 scan.
                # Neither consume nor renew the allowance on a duplicate.
                if state == 0 and reg == self.jaw:
                    return
                self.release_transition = False
                if state == 0 and reg < self.jaw:
                    return
            direction = 1 if self.opening else -1
            require((reg-self.jaw)*direction >= -1, "unexpected jaw reversal")
            if state == 1 and abs(reg-self.command_reg) <= AT_TARGET_COUNTS:
                self.jaw_since = None
        else:
            require(state == 1 and abs(reg-self.command_reg) <= AT_TARGET_COUNTS,
                    "uncommanded jaw change")

    def hand_shift(self, ref, basis):
        pose = self.controls.pose if self.controls.smoother is not None else self.controls.last[5]
        delta = np.subtract(pose[:3], ref[:3])
        if not self.settings.table_aligned:
            return basis @ delta
        # Resolve displacement in the two measured unit directions in XR (x, -z).
        # Keep this linear so a turn mid-grip cannot rescale the first leg.
        forward, right = map(radians, self.settings.table_axes_deg)
        det = cos(forward-right)
        x, y, z = BASIS @ delta
        return np.array([(cos(forward)*x - sin(forward)*y)/det,
                         (sin(right)*x + cos(right)*y)/det, z])

    def hand_delta(self):
        ctl = self.controls
        if ctl.anchor is None or ctl.clutch.mode != "FOLLOW":
            return None
        basis = Rotation.from_euler("z", ctl.heading).as_matrix() @ BASIS
        shift = self.hand_shift(ctl.anchor, basis)
        return dict(xyz_mm=(10*self.settings.translation*shift).tolist(),
                    angle_deg=float(self.settings.rotation/100*np.degrees(np.linalg.norm(ctl.turn))),
                    alignment_deg=float(np.degrees(ctl.heading)))

    def hand_target(self):
        """Latest fingertip goal relative to this grip's measured origin."""
        ctl = self.controls
        require(ctl.clutch.mode == "FOLLOW" and ctl.anchor is not None, "no hand anchor")
        q = self.actual[0, :6]
        if self.motion.anchors[0] is None:
            self.motion.grip(0, ctl.anchor, q, ctl.heading)
            if self.rmpflow is not None:
                self.rmpflow.reset = True
        return self.relative_target()

    def relative_target(self):
        """Read the mapped pose without changing the grip or planner state."""
        ctl = self.controls
        ref, pos, rot, basis = self.motion.anchors[0]
        shift = self.hand_shift(ref, basis)
        requested_pos = pos+self.settings.translation/100*shift
        requested_rot = Rotation.from_rotvec(self.settings.rotation/100*(basis @ ctl.turn))*rot
        return requested_pos, requested_rot

    def jaw_target(self):
        if self.jaw_since is not None:
            return None
        ctl = self.controls
        desired = self.curve.register(ctl.clutch.request_mm)
        if self.held_at is not None or self.dropped:
            # A loose trigger at contact, startup or re-grip must never drop
            # the load. Require a squeeze and a full release in this grip.
            if ctl.clutch.trigger == 1.:
                self.release_epoch = ctl.epoch
            if self.release_epoch != ctl.epoch or ctl.clutch.trigger != 0.:
                return None
        return desired if abs(desired-self.jaw) > AT_TARGET_COUNTS else None

    def arm_step(self, position, rotation):
        """Interpolate the fingertip pose, then check the resulting joint step."""
        # The cabinet override is telemetry. Bound each step by the configured
        # joint rates, using at most one 50 ms interval at slow planning rates.
        step = self.joint_rate * min(self.settings.period, PERIOD)
        previous = self.last_goal[0, :6]
        actual = self.actual[0, :6]
        target = self._interpolate(previous, actual, step, position, rotation)
        if target is None:
            # If the encoder trails a reversing command, a step from the
            # measurement toward the latest hand pose may still fit both
            # budgets. Never reconstruct the missed intermediate commands.
            target = self._interpolate(actual, previous, step, position, rotation)
        return target

    def _interpolate(self, start, other, step, position, rotation):
        origin, attitude, links = self.motion.tool(0, start)
        shift = position - origin
        turn = (rotation * attitude.inv()).as_rotvec()
        # Size the Cartesian step from the local Jacobian before doing IK.
        # A distant goal can cross a singularity even when this step is fine.
        delta = self.motion.joint_delta(0, origin, links, shift, turn)
        fraction = 1.
        for attempt in range(9):
            room = np.minimum(step, step + np.sign(delta)*(other-start))
            ratio = np.divide(room, abs(delta), out=np.ones(6), where=delta != 0)
            scale = ratio.min()
            if scale <= 0:
                break
            if scale < 1. or attempt:
                fraction *= min(scale, 1.) * .99
            target = self.motion.solve(0, start, origin + fraction*shift,
                                       Rotation.from_rotvec(fraction*turn)*attitude)
            # Recheck the nonlinear solution against both joint references.
            # Use its actual delta to shorten the next attempt if necessary.
            delta = target - start
            if (np.all(abs(delta) <= step+1e-9) and
                    np.all(abs(target-other) <= step+1e-9)):
                return target
        # No feasible increment on this sample. The previous goal may itself
        # now be too far ahead of the encoder, so don't resend it either.
        return None

    def plan(self, *, start=False):
        """Build one requested path action, streamed point or Modbus write."""
        self.candidate = None
        ctl = self.controls
        require(not ctl.released and self.submitted is None, "no current stream input")
        q = self.actual[0, :6]
        target = self.hand_target()
        if self.rmpflow is None:
            next_q = self.arm_step(*target)
        elif start:
            next_q = q
        else:
            # No neutral RMP step: posture and limit terms must not advance
            # the arm by themselves after a clutch reset. Jaw stays live.
            next_q = self.motion.stationary_pickup(0, ctl.last[5])
            if next_q is None:
                velocity = np.zeros(6) if self.rmpflow.reset else self.velocity
                next_q = self.rmpflow.plan(q, target, self.last_goal[0, :6], velocity=velocity)
        if next_q is None:
            return None
        reg = self.jaw if self.held_at is not None or self.dropped else self.command_reg
        desired = None if start or self.fixed_jaw else self.jaw_target()
        if start:
            require(self.jaw_since is None, "jaw still in motion")
            cmd = Request("start", tuple(q), reg)
        elif desired is not None:
            cmd = Request("jaw", tuple(self.last_goal[0, :6]), desired)
        else:
            cmd = Request("arm", tuple(next_q), reg)
        self.candidate = (cmd, ctl.epoch)
        return cmd

    def claim(self, cmd):
        require(not self.fixed_jaw or cmd.kind in ("start", "arm"), "fixed jaw session")
        proof, self.candidate = self.candidate, None
        ctl = self.controls
        require(proof is not None and proof[0] is cmd and proof[1] == ctl.epoch
                and ctl.clutch.mode == "FOLLOW" and not ctl.released and self.submitted is None,
                "unverified or repeated stream target")
        self.submitted = proof

    def accepted(self, cmd, index):
        require(self.submitted is not None and self.submitted[0] is cmd, "unmatched target")
        self.submitted = None
        self.record_goal(cmd, index)

    def record_goal(self, cmd, index):
        """Update the feedback model after an acknowledged or simulated event."""
        self.last_goal = cmd.point(self.curve)
        if cmd.kind == "jaw":
            self.release_transition = False
            self.jaw_since = index
            self.opening = cmd.jaw > self.jaw
            self.release_epoch = None
            self.command_reg = cmd.jaw

    def release_grip(self):
        """Forget arm intent without modifying in-flight gripper feedback."""
        self.motion.release(0)
        self.candidate = self.controls.anchor = self.controls.pose = None
        self.controls.turn.fill(0.)
        if self.controls.smoother is not None:
            self.controls.smoother.reset()
        self.release_epoch = None
        self.velocity.fill(0.)
        self.feedback_time = None
        if self.rmpflow is not None:
            self.rmpflow.reset = True
            self.rmpflow.last_q = None

    def stopped(self):
        self.last_goal = self.actual.copy()
