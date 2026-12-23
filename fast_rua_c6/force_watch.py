"""Continuous C6 wrench readback. Only the motion process decides when to halt."""
import ctypes as ct
import json
import math
from pathlib import Path
import select
import socket
import subprocess
import sys
import time


def read_wrench(sdk, handle):
    from read_force import ForceData

    data = ForceData()
    started = time.monotonic()
    rc = sdk.cr_force_data_get(handle, ct.byref(data))
    end = time.monotonic()
    if rc or not all(map(math.isfinite, [*data.raw, *data.control])):
        return {"available": False, "reason": "invalid force feedback", "rc": rc}
    return {"available": True, "raw": list(data.raw), "control": list(data.control),
            "mode": int(data.mode), "time": end, "read_seconds": end - started}


def reader(channel):
    # The C6 SDK has process-local connection state. Never share the writer handle.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "calibration"))
    from read_pose import connection

    with connection() as link:
        while not select.select([channel], [], [], 0)[0]:
            sample = read_wrench(*link)
            channel.sendall(json.dumps(sample, allow_nan=False).encode())
            if not sample["available"]:
                break


def contact_observation(contact, sample):
    if not sample["available"]:
        contact.update(status="feedback_unavailable", sample=sample)
        return True
    delta = [a - b for a, b in zip(sample["raw"], contact["baseline"]["raw"])]
    change = math.hypot(*delta[:3])
    # The threshold stops motion throughout descent. Only a sample taken
    # during the slow finish can contribute to a release decision.
    early = ("seat_step" in contact and
             sample["time"] - sample["read_seconds"] < contact.get("seat_started", math.inf))
    if early:
        contact["approach_peak"] = max(change, contact.get("approach_peak", 0.))
    elif "seat_step" in contact:
        contact["seat_samples"] = contact.get("seat_samples", 0) + 1
    contact.update(force_change_norm=change, torque_change_norm=math.hypot(*delta[3:]),
                   peak_force_change_norm=max(change, contact.get("peak_force_change_norm", 0.)),
                   raw_delta=delta, sample=sample)
    if change >= contact["threshold"]:
        contact["status"] = "early_contact" if early else "contact_detected"
        return True
    return False


class ForceWatch:
    """Ordered feedback, including every crossing in the contact window."""
    def __init__(self, contact):
        self.contact = contact
        self.channel, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
        try:
            with child:
                self.process = subprocess.Popen(
                    [sys.executable, "-I", "-B", __file__, str(child.fileno())],
                    pass_fds=(child.fileno(),), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        except BaseException:
            self.channel.close()
            raise

    def wait(self, row, until=0., *, after=None, deadline=None):
        """Watch through a scheduled wait, then drain all replies before submitting."""
        while self.contact["status"] == "pending":
            latest = self.contact.get("sample")
            need = after is not None and (latest is None or latest["time"] <= after)
            end = deadline if need else until
            if not select.select([self.channel], [], [], max(0., end - time.monotonic()))[0]:
                if not need:
                    return False
                sample = {"available": False, "reason": "force feedback timed out"}
            else:
                try:
                    packet = self.channel.recv(4096)
                except ConnectionError:
                    packet = b""
                sample = json.loads(packet) if packet else {
                    "available": False, "reason": "force reader disconnected"}
            row.setdefault("wrench_samples", []).append(sample)
            row["wrench"] = sample
            if contact_observation(self.contact, sample):
                return True
        return True

    def disconnect(self):
        # No child join or socket error may delay the cabinet halt verification.
        try:
            self.channel.close()
        except OSError:
            pass

    def close(self):
        self.disconnect()
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


if __name__ == "__main__":
    with socket.socket(fileno=int(sys.argv[1])) as stream:
        try:
            reader(stream)
        except (BrokenPipeError, ConnectionResetError):
            pass  # Parent halted the approach during a read.
