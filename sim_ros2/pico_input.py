"""Read PICO controller reports. No ROS, no robot SDK, no motion endpoint."""
import json
import math
from pathlib import Path
import signal
import subprocess
import sys
import time

SIDES = ("right",)
MIN_MM, MAX_MM = 0.05, 145.0
MATCH_MM = 3.0
STALE_NS = 150_000_000


class TrackingBreak(ValueError):
    """A valid sample that cannot continue the previous relative motion."""


class FrameReader:
    """An append may straddle a read. Never interpret an unfinished line."""
    def __init__(self):
        self.tail = b""

    def feed(self, chunk):
        lines = (self.tail + chunk).split(b"\n")
        self.tail = lines.pop()
        if len(self.tail) > 1024:
            raise ValueError("Oversized PICO record")
        return [json.loads(line) for line in lines]


def validate_pose(pose, side):
    if (not isinstance(pose, list) or len(pose) != 7
            or not all(type(x) in (int, float) and math.isfinite(x) for x in pose)
            or not 0.98 <= math.hypot(*pose[3:]) <= 1.02):
        raise ValueError("Invalid PICO " + side + " pose")


def validate(frame, previous=None, live=False, *, check_interval=True,
             check_motion_jump=True):
    # A five-field row is the right half of an archived gripper-only clip.
    if not isinstance(frame, list) or len(frame) not in ((6, 7) if live else (5, 6, 7)):
        raise ValueError("Missing PICO controls")
    if len(frame) == 7 and frame[6] is not None:
        if type(frame[6]) not in (int, float) or not -math.pi <= frame[6] <= math.pi:
            raise ValueError("Invalid PICO heading")
    host, device, focus, *values = frame[:5]
    if focus is not True or any(type(t) is not int or t <= 0 for t in (host, device)):
        raise ValueError("Lost tracking focus or invalid timestamp")
    if not all(type(x) in (int, float) and 0 <= x <= 1 for x in values):
        raise ValueError("Invalid grip or trigger")
    for side, pose in zip(SIDES, frame[5:]):
        validate_pose(pose, side)
    if previous:
        if len(frame) != len(previous):
            raise ValueError("PICO recording format changed")
        if host <= previous[0] or device <= previous[1]:
            raise ValueError("Duplicate or out-of-order PICO input")
        if check_interval and (device - previous[1] >= STALE_NS or
                               live and host - previous[0] >= STALE_NS):
            raise TrackingBreak("Interrupted PICO tracking")
        for i, pose in enumerate(frame[5:6]):
            prior = previous[5+i]
            # Ignore quaternion sign flips. Tracking origin changes while holding
            # a controller must not be interpreted as deliberate wrist motion.
            if check_motion_jump and previous[3+i*2] > .30 and frame[3+i*2] > .30:
                dot = sum(a*b for a,b in zip(pose[3:], prior[3:]))
                cos_half = abs(dot) / (math.hypot(*pose[3:])*math.hypot(*prior[3:]))
                distance = math.dist(pose[:3], prior[:3])
                if distance > .10 or cos_half < math.cos(math.radians(17.5)):
                    degrees = 2*math.degrees(math.acos(min(1., cos_half)))
                    raise TrackingBreak(f"PICO tracking jump on {SIDES[i]} "
                                        f"({distance*1000:.1f} mm, {degrees:.1f} deg)")


def right_clip(rows, *, keep_heading=False, simulation=False):
    """Extract only right input from old dual 7/9-field logs."""
    if len(rows) < 2 or not isinstance(rows[0], list):
        raise ValueError("Empty or invalid PICO recording")
    width = len(rows[0])
    if width not in (6, 7, 9):
        raise ValueError("Unknown PICO recording format")
    # Seven fields also occur in legacy dual-trigger clips (no pose).
    headed = width == 7 and isinstance(rows[0][5], list)
    result = []
    for row in rows:
        if not isinstance(row, list) or len(row) != width:
            raise ValueError("PICO recording format changed")
        if headed:
            if not keep_heading:
                row = row[:6]
        elif width != 6:
            row = row[:3] + row[5:7] + row[8:]
        # Simulation consumes discontinuities in order, including the regrip.
        validate(row, result[-1] if result else None, check_interval=not simulation,
                 check_motion_jump=not simulation)
        result.append(row)
    return result


def head_alignment(head):
    """Yaw aligning the horizontal projection of headset forward with table +Y."""
    if not isinstance(head, dict) or head.get("status") == 0:
        return None
    try:
        pose = [float(x) for x in head["pose"].split(",")]
        validate_pose(pose, "head")
    except (KeyError, AttributeError, ValueError):
        return None
    x, y, z, w = pose[3:]
    # XR forward is -Z. Discard pitch and roll, and keep table Z vertical.
    right = -2*(x*z + w*y)
    forward = w*w + z*z - x*x - y*y
    if math.hypot(right, forward) < 1e-6:
        return None
    return math.atan2(right, forward)


def decode(line, now, *, with_heading=False):
    if "device data" not in line:
        return None
    report = json.loads(line.split("device data", 1)[1])
    if report["functionName"] != "Tracking":
        return None
    data = json.loads(report["value"])
    frame = [now, data["timeStampNs"], data["appState"]["focus"]]
    poses = []
    for side in SIDES:
        hand = data["Controller"][side]
        pose = [float(x) for x in hand["pose"].split(",")]
        validate_pose(pose, side)
        poses.append(pose)
        frame.extend([hand["grip"], hand["trigger"]])
    frame.extend(poses)
    if with_heading:
        frame.append(head_alignment(data.get("Head")))
    return frame


class Clutch:
    """One independent clutch per side. Never snap to a mismatched trigger."""
    def __init__(self):
        self.mode = "RELEASE"
        self.trigger = self.grip = 0.
        self.last_delta = None
        self.limit_joint = None

    def require_regrip(self, joint):
        self.mode = "RELEASE"
        self.last_delta = None
        self.limit_joint = joint

    def update(self, grip, trigger, held_mm):
        self.grip, self.trigger = grip, trigger
        if grip <= 0.30:
            self.mode, self.last_delta = "HOLD", None
        elif grip >= 0.60 and self.mode == "HOLD":
            self.limit_joint = None
            self.mode = "MATCH"
        if self.mode == "MATCH":
            diff = self.request_mm - held_mm
            if abs(diff) <= MATCH_MM or (self.last_delta is not None and self.last_delta*diff <= 0):
                self.mode = "FOLLOW"
            self.last_delta = diff

    @property
    def request_mm(self):
        return MIN_MM + (MAX_MM - MIN_MM)*(1.0 - self.trigger)

    def target_mm(self, previous_mm, dt):
        if self.mode != "FOLLOW":
            return previous_mm
        limit = 120.0 * dt
        return max(previous_mm-limit, min(previous_mm+limit, self.request_mm))


def round_dir(base, index):
    return base / f"reset-{index:03}" if index else base


class RoundWriter:
    """Keep the XR connection while a manual reset rebuilds the simulation."""
    def __init__(self, base):
        self.base = base
        self.index = 0
        self.subround = 0
        self.out = base
        self.stream = None
        self.previous = None

    def close(self):
        if self.stream:
            self.stream.close()
            self.stream = None
        self.previous = None

    def feed(self, line, now):
        # Each new folder is created by Isaac after disposing of the old stage.
        while round_dir(self.base, self.index+1).is_dir():
            self.close()
            self.index += 1
            self.subround = 0
            self.out = round_dir(self.base, self.index)
        # The panel owns the outer round. Isaac owns resets within that round.
        if self.index:
            root = round_dir(self.base, self.index)
            while round_dir(root, self.subround+1).is_dir():
                self.close()
                self.subround += 1
                self.out = round_dir(root, self.subround)
        if "server connect" in line:
            (self.base/"receiver.ready").touch()
        if (not (self.out/"sim.ready").exists() or (self.out/"blocked").exists()
                or (self.out/"receiver.error").exists() or (self.out/"ended").exists()):
            return
        try:
            if any(tag in line for tag in ("device missing", "server disconnect", "device find")):
                # A missing report is an input gap. The C6 session keeps its
                # last target and sends no new point until reports resume.
                return
            cycle_input = (self.out/"cycle.input").exists()
            frame = decode(line, now, with_heading=cycle_input or (self.out/"head.input").exists())
            if frame is None:
                return
            # Live simulation needs both samples to cancel interpolation and
            # re-anchor at the next grip. Keep the raw pair for diagnostics.
            defer_tracking = cycle_input or (self.out/"sim.input").exists()
            validate(frame, self.previous, live=True,
                     check_interval=not defer_tracking,
                     check_motion_jump=not defer_tracking)
            if not self.stream:
                self.stream = (self.out/"buttons.jsonl").open("ab", buffering=0)
                print("PICO_TRACKING_READY", self.index, flush=True)
            self.previous = frame
            self.stream.write((json.dumps(frame, allow_nan=False)+"\n").encode())
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            self.close()
            (self.out/"receiver.error").write_text(str(exc))


def receive(out, *, client_only=False):
    root = Path(__file__).resolve().parents[1] / "XRoboToolkit"
    runtime = str(root / "runtime")
    (root / "runtime").mkdir(exist_ok=True, mode=0o700)
    # The local XR service can reach the headset. It cannot write into the simulator.
    cmd = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
           "--tmpfs", "/tmp", "--tmpfs", "/run", "--unshare-pid", "--die-with-parent",
           "--bind", runtime, runtime, "--chdir", str(root), "--clearenv",
           "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8",
           "/bin/bash", "./check_pico.sh"]
    if client_only:
        # Subscribe to the already running local service without dropping
        # its headset connection. No service restart or automatic retry.
        app = str(root/"pc/opt/apps/roboticsservice")
        cmd[-2:] = ["--chdir", app, "--setenv", "HOME", "/tmp",
                    "--setenv", "LD_LIBRARY_PATH", f"{app}:{app}/lib:{app}/SDK/x64",
                    "./ConsoleDemo"]
    else:
        # The vendor writes a PID from inside --unshare-pid. A new namespace
        # reuses that PID and the old Qt lock looks live for ~30 s. Keep the
        # vendor's instance state private, but share the logs and the real
        # exclusive runtime/session.lock acquired by check_pico.sh.
        data = root / "runtime/data/PICOBusinessSuitData"
        logs = data / "log"
        logs.mkdir(mode=0o700, parents=True, exist_ok=True)
        cmd[-2:-2] = ["--tmpfs", str(data), "--bind", str(logs), str(logs)]
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    writer = RoundWriter(out)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for line in proc.stdout:
            writer.feed(line, time.monotonic_ns())
        raise RuntimeError(f"PICO receiver exited (code {proc.wait()})")
    finally:
        writer.close()
        proc.terminate()
        proc.wait(timeout=4)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        receive(folder, client_only=sys.argv[2:] == ["--client-only"])
    except Exception as exc:
        (folder/"receiver.fatal").write_text(str(exc))
        raise
