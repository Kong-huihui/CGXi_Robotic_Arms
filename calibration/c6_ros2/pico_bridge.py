"""PICO -> calibrated right C6. Replay cannot construct an SDK connection."""
import argparse
from contextlib import nullcontext
from dataclasses import asdict
import gc
import json
import os
from pathlib import Path
import signal
import time

import numpy as np
from pxr import Usd
import rclpy
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import JointState

from clearance import SCENE
from link import Pair, NAMES
from parallel_feedback import ParallelPair, snapshot
from pico_device import Cabinet, Mock, ReadOnly, STOPPED
from pico_stream import PathAction
from pico_guard import PERIOD, require
from pico_settings import Settings
from read_pose import connection
from sim_ros2.pico_input import FrameReader, STALE_NS, right_clip
from sim_ros2.pico_metrics import comparison

TICK = int(PERIOD * 1e9)


class PanelStop(Exception):
    """Normal cancellation, including while waiting for the first XR sample."""


def check_panel(folder):
    if (folder/"stop.request").exists():
        raise PanelStop
    owner = os.environ.get("PICO_C6_PANEL_PID")
    if not owner:
        return
    try:
        os.kill(int(owner), 0)
    except ProcessLookupError:
        raise PanelStop from None


def demonstration():
    # A neutral release, regrip at the measured closed trigger, lift, open,
    # release while moving, regrip at a new origin, close, then release.
    for k in range(124):
        grip = 1. if 6 <= k < 44 or 62 <= k < 111 else 0.
        y = min(.080, max(0., (k-10)*.008))
        if k >= 44:
            y += .012
        trigger = .96 if 25 <= k < 60 or 66 <= k < 82 else (.974 if 60 <= k < 66 else 1.)
        stamp = (k+1)*TICK
        yield [stamp, stamp, True, grip, trigger, [0., y, 0., 0., 0., 0., 1.]]


def diagnostic():
    """A scripted 0.5 mm vertical fingertip target, then a release."""
    for k in range(80):
        stamp = (k+1)*TICK
        grip = 1. if 5 <= k < 65 else 0.
        y = min(.0005, max(0., (k-15)*.00005)) / (Settings().translation/100)
        yield [stamp, stamp, True, grip, 1., [0., y, 0., 0., 0., 0., 1.]]


class Replay:
    def __init__(self, rows):
        self.rows = right_clip(rows, keep_heading=True)
        require(len(self.rows[0]) in (6, 7), "6-DoF input required")
        self.index = 0
        self.start = self.rows[0][1]

    def sample(self, index):
        # Device time only. Use the same validation on the resampled host timeline.
        now = self.start + index*TICK
        out = []
        while self.index < len(self.rows) and self.rows[self.index][1] <= now:
            r = self.rows[self.index]
            out.append([r[1], *r[1:]])
            self.index += 1
        return out, now

    def finished(self):
        return self.index == len(self.rows)


class Receiver:
    def __init__(self, folder):
        self.folder = folder
        self.reader = FrameReader()
        self.source = None
        self.fence = 0
        self.cycle_input = True

    def check(self):
        check_panel(self.folder)
        for label in ("receiver.error", "receiver.fatal", "ended", "blocked"):
            if (self.folder/label).exists():
                raise RuntimeError("PICO receiver stopped: "+label)

    def ready(self):
        (self.folder/"cycle.input").touch()
        (self.folder/"sim.ready").touch()
        print("WAIT_PICO   Release the right grip first. No automatic approach.", flush=True)
        path = self.folder/"buttons.jsonl"
        while not path.exists() or not path.stat().st_size:
            self.check()
            time.sleep(.005)
        self.check()
        self.source = path.open("rb", buffering=0)

    def synchronize(self):
        # Cabinet capture, USD setup and discovery may take several seconds.
        # No release, regrip or pose from that period can authorize a target.
        self.check()
        self.reader.feed(self.source.read())
        self.fence = time.monotonic_ns()

    def sample(self, index):
        self.check()
        data = self.source.read()
        rows = [r for r in self.reader.feed(data) if r[0] > self.fence]
        require(all(len(r) == 7 for r in rows), "Restart PICO receiver for headset alignment")
        self.check()
        return rows, time.monotonic_ns()

    def finished(self):
        return False


class Session:
    """One outstanding synchronous RPC. Never enqueue or replay an old hand pose."""
    def __init__(self, device, source, *, shadow=False, clock=time.monotonic):
        self.device, self.source, self.clock = device, source, clock
        self.guard = device.guard
        self.shadow = shadow
        self.live = getattr(source, "cycle_input", False)
        # At slow planning rates keep servicing release, stop and cabinet
        # feedback near 20 Hz. Only every nth cycle may issue a new target.
        self.stride = max(1, round(Settings().hz / self.guard.settings.hz)) if self.live else 1
        self.interval = self.guard.settings.period / self.stride
        self.closed = self.failed = self.running = self.stopping = False
        self.waited_start = False
        self.seed_index = None
        self.last_status = None
        self.index = 0
        self.last_input = -1
        self.previous_end = self.last_send = -np.inf
        self.prepared = None
        self.counts = dict(start=0, arm=0, jaw=0, stopped=0, preview=0)
        self.actions = []
        self.peak_ms = 0.
        self.peak_tip = 0.
        self.minimum_interval = np.inf

    def inputs(self):
        g = self.guard
        rows, now = self.source.sample(self.index)
        ctl = g.controls
        ctl.feed(rows, now, g.width, self.running or self.stopping, cycle_input=self.live)
        if ctl.released or self.stopping:
            self.drop_grip()
            if not self.stopping and not self.running and ctl.last and ctl.last[3] <= .30:
                ctl.clutch.update(ctl.last[3], ctl.last[4], g.width)
        return now

    def drop_grip(self):
        """Keep feedback alive, discard the entire grip and require a new edge."""
        g = self.guard
        ctl = g.controls
        g.release_grip()
        ctl.released = False
        ctl.clutch.require_regrip(None)
        ctl.epoch += 1
        self.prepared = None

    def stop_once(self):
        if not self.running:
            return
        self.running = False
        self.stopping = True
        self.prepared = None
        self.guard.candidate = None
        self.actions.append(dict(index=self.index, runControl=PathAction.STOP))
        if not self.shadow:
            try:
                self.device.stop()
            except Exception as exc:
                raise RuntimeError(f"STOP UNCONFIRMED: {exc}") from exc
        self.counts["stopped"] += 1

    def finish(self):
        if self.closed:
            return
        self.closed = True
        self.guard.candidate = None
        try:
            self.stop_once()
        finally:
            if self.stopping and not self.shadow:
                try:
                    if (isinstance(self.device, Cabinet) and self.last_status
                            and self.last_status["gripper"].get("0x0201") == 3):
                        self.device.verify_halt(after_drop=True)
                    else:
                        self.device.verify_halt()
                except Exception as exc:
                    raise RuntimeError(f"STOP UNCONFIRMED: {exc}") from exc

    def tick(self, pair, due, *, scheduled=False):
        require(not self.failed and not self.closed, "session already blocked or ended")
        self.failed = True
        try:
            row = self._step(pair, due, scheduled)
        except BaseException as cause:
            try:
                self.finish()
            except Exception as exc:
                raise RuntimeError(f"{cause} / {exc}") from cause
            if (self.stopping and isinstance(self.device, Cabinet)
                    and str(cause) == "gripper object dropped"):
                raise RuntimeError(f"{cause} / 夹爪报告掉落，手臂已停稳，跟随已结束") from cause
            raise
        self.failed = False
        self.index += 1
        return row

    def _plan_latest(self):
        """Recheck the grip after IK, including when no step is feasible."""
        g = self.guard
        ctl = g.controls
        sample, epoch = ctl.last[0], ctl.epoch
        cmd = g.plan(start=not self.running)
        latest = self.inputs()
        if ctl.anchor is None or ctl.epoch != epoch:
            g.candidate = None
            self.stop_once()
            return "stop", None
        if not self.fresh(latest, sample):
            require(self.live, "changed stream target")
            g.candidate = None
            return "wait_input", None
        self.last_input = ctl.last[0]
        if self.last_input != sample:
            cmd = g.plan(start=not self.running)
            if self.live and g.rmpflow is not None:
                latest = self.inputs()
                if ctl.anchor is None or ctl.epoch != epoch:
                    g.candidate = None
                    self.stop_once()
                    return "stop", None
        if self.live and g.rmpflow is not None and latest-self.last_input >= STALE_NS:
            g.candidate = None
            return "wait_input", None
        if cmd is None:
            return "wait_feedback", None
        return cmd.kind, cmd

    def _step(self, pair, due, scheduled):
        g, d = self.guard, self.device
        ctl = g.controls
        parallel = isinstance(pair, ParallelPair)
        if scheduled:
            # SDK writes block through the reply. Only the planning clock
            # schedules feedback, never the previous write's start time.
            if isinstance(d, ReadOnly) and not parallel:
                lead = due-.009-self.clock()
                if lead > 0:
                    time.sleep(lead)
                d.sample_bus(shadow_running=self.shadow and self.running)
            remaining = due-self.clock()
            if remaining > 0:
                time.sleep(remaining)
        self.inputs()
        released = self.running and ctl.anchor is None
        if released:
            self.stop_once()
        if parallel:
            row = pair.frame(self.index, None, streaming=self.running)
        else:
            row = pair.frame(self.index, None, target=False)
        now = self.clock()
        require(row["index"] == self.index and self.previous_end < row["started"]
                and row["started"] <= row["received"] <= now,
                "late or unordered feedback")
        self.previous_end = row["received"]
        bus = row.get("bus_requested", due)
        cached = row.get("bus_cached", False)
        recheck_ms = None
        require(bus <= row.get("bus_received", due) <=
                (row["tool_end"] if parallel else row["started"]),
                "misordered RS485 configuration")
        self.last_status = {k: row[k] for k in
                            ("index", "mode", "moving", "path_status", "path_index",
                             "gripper", "jaw_command")}
        self.last_status["observed_unix_ns"] = time.time_ns()
        stopped = row["path_status"] in STOPPED
        owned = row["path_status"] == 1 and row["path_index"] == d.path_index
        if self.running and not self.shadow:
            # moveType=0 executes the downloaded point directly. An idle
            # trajectory-file status does not mean that the stream ended.
            require(stopped or owned, "foreign active path")
        else:
            require(stopped or (self.stopping and owned), "unexpected active path")
        # Accelerated replay can compute 50 ms of motion in a few ms. Only
        # its mock encoder uses the recorded timeline for velocity estimation.
        accelerated = not scheduled and type(d) is Mock and isinstance(self.source, Replay)
        if accelerated and g.rmpflow is not None:
            row = dict(row, replay_time=self.index*PERIOD)
        # The seed is the measured pose. Its RPC reply may precede the
        # mode transition. Validate one stationary sample as idle, without
        # submitting any targets or repeating the seed.
        streaming = self.running and not self.shadow
        wait_start = (streaming and self.seed_index == self.index - 1
                      and row["mode"] == 103 and row["moving"] == 0 and stopped)
        if streaming and self.waited_start:
            require(row["mode"] != 103, "passthrough start unconfirmed (mode 103 twice)")
        settled = g.feedback(row, running=streaming and not wait_start, stopping=self.stopping)
        self.waited_start = wait_start
        lag = g.last_goal[0, :6] - g.actual[0, :6]
        stamp = self.inputs()
        kind = "stop" if released else None
        cmd = ack = jaw_cmd = arm_sent = arm_ack = None
        if self.stopping:
            # During braking the separately queried target can be newer than
            # this feedback frame. Re-anchor on settled encoder readings.
            if not released and stopped and settled and g.jaw_since is None and d.queue_empty():
                g.stopped()
                self.stopping = False
        elif self.running and ctl.anchor is None:
            self.stop_once()
            kind = "stop"
        elif wait_start:
            kind = "wait_start"
        elif ctl.clutch.mode == "FOLLOW" and self.index % self.stride:
            kind = "feedback_only"
        elif ctl.clutch.mode == "FOLLOW" and not self.fresh(stamp):
            # No new usable hand sample means no new target. Keep reading the
            # cabinet, and continue from the next fresh hand sample.
            kind = "wait_input"
        elif ctl.clutch.mode == "FOLLOW":
            # Startup checks use separate cycles; no movement or old target is
            # retained while waiting for the slot and queue reads.
            self.last_input = ctl.last[0]
            if not self.running and self.prepared != ("ready", ctl.epoch):
                d.idle(g.actual[0, :6])
                d.free_slot()
                kind = "slot"
                self.prepared = ("ready", ctl.epoch)
            else:
                kind, cmd = self._plan_latest()
                if kind == "jaw" and cached:
                    # A trigger change can arrive during feedback. Check the
                    # slave before writing and re-sample grip/release after IO.
                    before = self.clock()
                    d.refresh_bus()
                    recheck_ms = (self.clock()-before)*1000
                    kind, cmd = self._plan_latest()
                if cmd is not None:
                    sent = self.clock()
                    if scheduled and cmd.kind in ("start", "arm"):
                        self.minimum_interval = min(self.minimum_interval, sent-self.last_send)
                    if cmd.kind in ("start", "arm"):
                        self.last_send = sent
                    if kind == "jaw":
                        jaw_cmd = cmd
                    if kind == "start":
                        self.actions.append(dict(index=self.index, operation="stream_seed",
                                                 runControl=PathAction.PAUSE))
                        self.running = True
                        self.prepared = None
                    if self.shadow:
                        self.counts["preview"] += 1
                        g.candidate = None
                    else:
                        d.submit(cmd)
                        ack = (self.clock()-sent)*1000
                        if kind == "arm":
                            arm_sent, arm_ack = sent, ack
                        if kind == "start":
                            self.seed_index = self.index
                        g.accepted(cmd, self.index)
                        self.counts[kind] += 1
                    self.inputs()
                    if ctl.anchor is None:
                        self.stop_once()
                    elif kind == "jaw" and not self.shadow:
                        # The jaw register and path download are separate
                        # synchronous RPCs. Both may complete in one input
                        # cycle; the next cycle reads both actual states.
                        arm_kind, arm = self._plan_latest()
                        if arm is None:
                            kind, cmd = arm_kind, None
                        else:
                            require(arm.kind == "arm", "unexpected second operation")
                            arm_sent = self.clock()
                            if scheduled:
                                self.minimum_interval = min(self.minimum_interval,
                                                            arm_sent-self.last_send)
                            self.last_send = arm_sent
                            d.submit(arm)
                            arm_ack = (self.clock()-arm_sent)*1000
                            ack += arm_ack
                            g.accepted(arm, self.index)
                            self.counts["arm"] += 1
                            cmd = arm
                            self.inputs()
                            if ctl.anchor is None:
                                self.stop_once()
        else:
            self.prepared = None
        actual_pose = g.motion.tool(0, g.actual[0, :6])
        tip = ((actual_pose[0]-g.start[0])*1000).tolist()
        tracking = None
        if (ctl.clutch.mode == "FOLLOW" and ctl.anchor is not None
                and g.motion.anchors[0] is not None and kind != "wait_input"):
            tracking = comparison(g.motion.anchors[0], ctl.last[5], g.relative_target(),
                                  actual_pose, ctl.epoch)
        self.peak_tip = max(self.peak_tip, float(np.linalg.norm(tip)))
        elapsed = (self.clock()-due)*1000
        self.peak_ms = max(self.peak_ms, elapsed)
        return dict(index=self.index, mode=ctl.clutch.mode, kind=kind, input=ctl.last, tracking=tracking,
                    replay_time=row.get("replay_time"),
                    arm_input_ns=self.last_input if arm_sent is not None else None,
                    previous_goal_minus_actual_deg=lag.tolist(),
                    actual_mm=g.width, trigger_mm=ctl.clutch.request_mm,
                    held=g.held_at is not None, jaw_command=g.command_reg,
                    release_armed=g.release_epoch == ctl.epoch,
                    hand_delta=g.hand_delta(), tip_from_start_mm=tip, q_deg=row["q_deg"],
                    seed_rpc=getattr(d, "seed_rpc", None) if kind == "start" else None,
                    cabinet=row["mode"], path_status=row["path_status"], path_index=row["path_index"],
                    intent=asdict(cmd) if cmd and kind in ("arm", "jaw") else None,
                    jaw_intent=asdict(jaw_cmd) if jaw_cmd else None,
                    arm_sent=arm_sent, arm_ack_ms=arm_ack,
                    tool_seq=row.get("seq"), overlap_ms=row.get("overlap_ms"),
                    arm_started=row.get("arm_started"), arm_received=row.get("arm_received"),
                    tool_start=row.get("tool_start"), tool_end=row.get("tool_end"),
                    bus_cached=cached, bus_recheck_ms=recheck_ms,
                    bus_age_ms=(row["received"]-row["bus_sampled"])*1000
                    if "bus_sampled" in row else None,
                    bus_ms=(0. if cached else (row["bus_received"]-bus)*1000)
                    if "bus_received" in row else None,
                    ack_ms=ack, cycle_ms=elapsed, gripper=row["gripper"],
                    started=row["started"], received=row["received"])

    def fresh(self, now, prepared=None):
        c = self.guard.controls
        return (c.last is not None and
                (not self.live or self.guard.rmpflow is None or
                 (now-c.last[0] < STALE_NS and c.last[0]-c.last[1]-c.offset_ns < STALE_NS)) and
                (c.last[0] > self.last_input if prepared is None else c.last[0] >= prepared))


def publish(pub, clock, result, curve):
    cmd = result["intent"]
    if cmd:
        msg = JointState(name=NAMES+["AG105_opening"],
                         position=[*np.deg2rad(cmd["joints"]), curve.mm(cmd["jaw"])*.001])
        msg.header.stamp = clock.now().to_msg()
        pub.publish(msg)


def execute(device, source, folder, mode, duration, *, one_grip=False):
    runner = Session(device, source, shadow=mode in ("shadow", "feedback-check"))
    if mode == "feedback-check":
        require(type(device) is ReadOnly, "feedback check is read-only")
    if isinstance(device, Cabinet):
        require((mode == "follow" and isinstance(source, Receiver)) or
                (mode == "trial" and isinstance(source, Replay)), "invalid live source")
    pair = ParallelPair(device) if isinstance(device, ReadOnly) else Pair(device.read, mock=True)
    settings = device.guard.settings
    info = dict(mode=mode, namespace=pair.ns, writes_enabled=mode in ("follow", "trial"),
                feedback="dual" if isinstance(pair, ParallelPair) else "mock",
                planner="rmpflow" if device.guard.rmpflow is not None else "current",
                fixed_jaw=device.guard.fixed_jaw, one_grip=one_grip,
                pose_smoothing=device.guard.controls.smoother is not None,
                joint_tuning=device.guard.rmpflow is not None,
                manual_recovery=device.guard.manual_recovery,
                grasp=device.guard.grasp, initial_held=device.guard.held_at is not None,
                transport="path", path_index=device.path_index, hand_gain=settings.translation/100,
                rotation_gain=settings.rotation/100, planning_hz=settings.hz,
                table_axes_deg=settings.table_axes_deg,
                cabinet_speed_percent=device.status["speed"],
                point_units="J1..6 degrees, jaw gap metres",
                source_time=device.record["time"], initial=device.guard.origin.tolist())
    (folder/"session.json").write_text(json.dumps(info, indent=2))
    print("PICO_C6", info, flush=True)
    pub = None if mode == "feedback-check" else pair.pc.create_publisher(JointState, "pico_checked_intent", 1)
    live = isinstance(source, Receiver)
    try:
        pair.ready()
        gc.collect()
        if live:
            source.synchronize()
        scheduled = live or isinstance(device, ReadOnly) or bool(getattr(device, "ack_ms", 0))
        next_frame = time.monotonic()+.010
        last_mode = None
        with (folder/"trace.jsonl").open("x", buffering=1) as trace:
            while not source.finished() and (duration is None or runner.index < duration/runner.interval):
                if not live:
                    check_panel(folder)
                # Rebase after an overrun so missed periods never cause a burst.
                due = max(next_frame, time.monotonic()) if scheduled else time.monotonic()
                result = runner.tick(pair, due, scheduled=scheduled)
                next_frame = due+runner.interval
                if pub is not None:
                    publish(pub, pair.pc.get_clock(), result, device.guard.curve)
                trace.write(json.dumps(result, allow_nan=False)+"\n")
                every = 4 if result["mode"] == "FOLLOW" else 20
                if result["mode"] != last_mode or result["kind"] in ("start", "stop", "jaw") or runner.index % every == 0:
                    print("PICO_FRAME", result["index"], result["mode"],
                          "gap_mm", round(result["actual_mm"], 2),
                          "trigger_mm", round(result["trigger_mm"], 2),
                          "hand_target_mm", np.round((result["hand_delta"] or {}).get("xyz_mm", []), 2),
                          "tip_from_start_mm", np.round(result["tip_from_start_mm"], 2),
                          "operation", result["kind"], flush=True)
                    last_mode = result["mode"]
                if one_grip and runner.counts["stopped"]:
                    break
            require(live or source.finished(), "replay exceeds duration")
    except PanelStop:
        # Session.tick may already have stopped the stream. finish is idempotent.
        raise
    except BaseException as exc:
        fault = dict(index=runner.index, error=repr(exc), running=runner.running,
                     last_status=runner.last_status, seed_rpc=getattr(device, "seed_rpc", None),
                     counts=runner.counts, max_completed_cycle_ms=runner.peak_ms)
        try:
            runner.finish()
        finally:
            (folder/"fault.json").write_text(json.dumps(fault, indent=2))
        raise
    finally:
        try:
            runner.finish()
        finally:
            pair.close()
            (folder/"actions.json").write_text(json.dumps(runner.actions, indent=2))
    return dict(**info, frames=runner.index, **runner.counts,
                runControl=[a["runControl"] for a in runner.actions if "runControl" in a],
                min_interval_ms=runner.minimum_interval*1000 if np.isfinite(runner.minimum_interval) else None,
                peak_tip_mm=runner.peak_tip,
                max_cycle_ms=runner.peak_ms, last_feedback=device.guard.actual.tolist())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["demo", "timed-demo", "replay", "stream", "preview", "shadow", "follow", "trial", "feedback-check"])
    parser.add_argument("--clip", type=Path)
    parser.add_argument("--grasp", action="store_true", help="allow an AG-105 grasp in follow/shadow")
    parser.add_argument("--rmpflow", action="store_true", help="Lula PICO teleoperation with trigger-controlled AG-105 at 20 Hz")
    parser.add_argument("--one-grip", action="store_true", help="end the live session on first release")
    parser.add_argument("--translation-percent", type=int, default=Settings().translation)
    parser.add_argument("--rotation-percent", type=int, default=Settings().rotation)
    parser.add_argument("--hz", type=int, default=Settings().hz)
    parser.add_argument("--table-axes-deg", type=float, nargs=2, metavar=("FORWARD", "RIGHT"))
    parser.add_argument("--mock-ack-ms", type=float, help="pace offline stream with synthetic replies")
    parser.add_argument("--seconds", type=int, help="optional session duration in seconds")
    parser.add_argument("--path-index", type=int, choices=range(10), default=1)
    args = parser.parse_args()
    require(args.seconds is None or args.seconds > 0, "duration must be positive")
    mode = args.mode
    settings = Settings(args.translation_percent, args.rotation_percent, args.hz,
                        args.table_axes_deg is not None, *(args.table_axes_deg or ()))
    require(settings == Settings() or mode in ("follow", "shadow", "timed-demo", "preview")
            or (mode == "replay" and settings.hz == 20),
            "custom settings require follow, shadow, preview, timed-demo or 20 Hz replay")
    require(not args.grasp or mode in ("follow", "shadow"), "grasp requires follow or shadow")
    require(not args.one_grip or mode in ("preview", "shadow", "follow"), "one grip requires live input")
    require(not args.rmpflow or (mode != "trial" and settings.hz == 20),
            "RMPflow requires 20 Hz and no scripted cabinet trial")
    require(mode == "stream" or (mode == "replay") == bool(args.clip), "invalid clip mode")
    require(args.mock_ack_ms is None or (mode == "stream" and np.isfinite(args.mock_ack_ms)
            and args.mock_ack_ms >= 0), "mock replies require offline stream")
    folder = Path(os.environ["PICO_C6_OUTPUT"])
    hardware = mode in ("shadow", "follow", "trial", "feedback-check")
    if hardware:
        require(os.environ.get("PICO_C6_DIRECT") == mode, "direct wired route not verified")
    if args.clip:
        path = args.clip.resolve(strict=True)
        require(path.is_relative_to(Path.cwd()) and path.is_file(), "project recording only")
        source = Replay([json.loads(line) for line in path.read_text().splitlines()])
    elif mode == "feedback-check":
        source = None
    elif mode in ("demo", "timed-demo", "stream", "trial"):
        source = Replay(list(diagnostic() if mode == "trial" else demonstration()))
    else:
        source = Receiver(folder)
    stage = Usd.Stage.Open(str(SCENE))
    rclpy.init(args=[], signal_handler_options=SignalHandlerOptions.NO)
    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    try:
        check_panel(folder)
        if isinstance(source, Receiver):
            source.ready()
        with connection() if hardware else nullcontext(None) as link:
            if mode in ("follow", "trial"):
                device = Cabinet(stage, *link, path_index=args.path_index, grasp=args.grasp,
                                  manual_recovery=args.grasp)
            elif mode in ("shadow", "feedback-check"):
                device = ReadOnly(stage, *link, path_index=args.path_index, grasp=args.grasp,
                                  manual_recovery=args.grasp)
                if mode == "feedback-check":
                    # Run the normal grip, IK, release and stop logic with a
                    # stationary reference. No command adapter or intent publisher.
                    trigger = 1.-(device.guard.width-.05)/(145.-.05)
                    source = Replay([[(k+1)*TICK, (k+1)*TICK, True, float(5 <= k < 207),
                                      trigger, [0., 0., 0., 0., 0., 0., 1.]]
                                     for k in range(215)])
            else:
                device = Mock(stage, 33.33 if mode == "timed-demo" else args.mock_ack_ms or 0.)
            device.guard.settings = settings
            if args.rmpflow:
                device.guard.enable_rmpflow(folder/"rmpflow.log", teleop=True)
            try:
                summary = execute(device, source, folder, mode, args.seconds, one_grip=args.one_grip)
            finally:
                if device.guard.rmpflow is not None:
                    device.guard.rmpflow.close()
            if mode in ("demo", "timed-demo"):
                require(summary["arm"] and summary["jaw"] and summary["stopped"], "incomplete demo")
            if mode == "feedback-check":
                final = snapshot(device)
                require(summary["preview"] and summary["stopped"] == 1 and
                        not any(summary[k] for k in ("start", "jaw", "arm")),
                        "incomplete read-only check")
                summary.update(final_mode=final["mode"], moving=final["moving"],
                               queue_empty=device.queue_empty(), motion_requests=0)
            (folder/"result.json").write_text(json.dumps(summary, indent=2))
            print("PICO_C6_COMPLETE", json.dumps(summary), flush=True)
    except PanelStop:
        print("PICO_PANEL_STOPPED", flush=True)
    except BaseException as exc:
        (folder/"blocked").write_text(repr(exc))
        print("PICO_C6_BLOCKED", repr(exc), flush=True)
        raise
    finally:
        if isinstance(source, Receiver) and source.source is not None:
            source.source.close()
        rclpy.shutdown()


if __name__ == "__main__":
    main()

