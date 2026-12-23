#!/usr/bin/env python3
"""Run on both ends: python3 audit_path.py INTERFACE UE_IP OUTPUT.json.

TCP counts include retransmissions. NIC deltas include all traffic and framing.
Match the observation interval on both hosts and compare the same direction.
Offloads can merge packets. Timestamps are local, not a one-way latency clock.
"""

import argparse
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import selectors
import signal
import socket
import struct
import subprocess
import tempfile
import time


EDGE = "10.45.0.1"
PORT = 22727


def local_address(dev):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,14}", dev):
        raise ValueError("invalid interface name")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        # Linux SIOCGIFADDR. No connection or network probe.
        data = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", dev.encode()))
    return socket.inet_ntoa(data[20:24])


def counters(dev):
    root = Path("/sys/class/net") / dev / "statistics"
    return {name: int((root / name).read_text()) for name in ("tx_bytes", "rx_bytes")}


def publish(path, report):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as tmp:
        try:
            json.dump(report, tmp, indent=2)
            tmp.write("\n")
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def direction(counter):
    return dict(packets=0, data_packets=0, tcp_payload_bytes=0, first_unix=None,
                last_unix=None, interface_counter=counter, interface_bytes=0)


def observe(line, report):
    # tcpdump -nn -tt -q prints lengths only. Never persist a line or client port.
    if "listening on " in line:
        report.update(status="running", ready=True)
        return
    drop = re.match(r"(\d+) packets? dropped by kernel", line)
    if drop:
        report["kernel_drops"] = int(drop[1])
        return
    match = re.match(r"(\d+\.\d+) IP ([\d.]+) > ([\d.]+): tcp (\d+)\b", line)
    if not match:
        if re.match(r"\d+\.\d+ IP ", line):
            report["unparsed"] += 1
        return
    stamp, src, dst, length = match.groups()
    server = f"{EDGE}.{PORT}"
    if dst == server and src.rpartition(".")[0] == report["ue_ip"]:
        d = report["uplink"]
    elif src == server and dst.rpartition(".")[0] == report["ue_ip"]:
        d = report["downlink"]
    else:
        return
    d["packets"] += 1
    d["data_packets"] += int(int(length) > 0)
    d["tcp_payload_bytes"] += int(length)
    if d["first_unix"] is None:
        d["first_unix"] = float(stamp)
    d["last_unix"] = float(stamp)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("interface")
    p.add_argument("ue_ip", type=ipaddress.IPv4Address)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    if not (ipaddress.IPv4Address("10.45.0.2") <= a.ue_ip <= ipaddress.IPv4Address("10.45.0.254")):
        p.error("expected an active lab UE address in 10.45.0.2-254")
    dev, ue = a.interface, str(a.ue_ip)
    local = local_address(dev)
    if local not in (ue, EDGE):
        p.error("interface has neither the requested UE address nor the UPF address")
    terminal = local == ue
    a.output.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    base = counters(dev)
    report = dict(status="starting", ready=False, interface=dev, ue_ip=ue, edge_ip=EDGE,
                  port=PORT, role="ue" if terminal else "upf", started_unix=time.time(),
                  uplink=direction("tx_bytes" if terminal else "rx_bytes"),
                  downlink=direction("rx_bytes" if terminal else "tx_bytes"),
                  unparsed=0, kernel_drops=None, interface_delta=dict(tx_bytes=0, rx_bytes=0))
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    publish(a.output, report)
    bpf = (f"ip and tcp and ((src host {ue} and dst host {EDGE} and dst port {PORT})"
           f" or (src host {EDGE} and src port {PORT} and dst host {ue}))")
    # Independent hard deadline survives loss of this process or the SSH session.
    cmd = ["sudo", "-n", "/usr/bin/timeout", "-k", "3s", "1796s", "/usr/bin/tcpdump",
           "-p", "-nn", "-tt", "-q", "-l", "--immediate-mode", "-s", "128", "-i", dev, bpf]
    proc = None
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, start_new_session=True,
                                env={**os.environ, "LC_ALL": "C"})
        buf = b""
        next_update = start
        ending = None
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdout, selectors.EVENT_READ)
            while True:
                now = time.monotonic()
                if (stopping or now - start >= 1792) and ending is None:
                    ending = now
                    proc.terminate()
                if ending is not None and now - ending > 5:
                    raise RuntimeError("capture did not exit")
                if now >= next_update:
                    if local_address(dev) != local:
                        raise RuntimeError("interface address changed")
                    current = counters(dev)
                    delta = {key: current[key] - base[key] for key in base}
                    if min(delta.values()) < 0:
                        raise RuntimeError("interface counters reset")
                    report.update(interface_delta=delta, updated_unix=time.time(),
                                  elapsed_s=round(now - start, 3))
                    for d in (report["uplink"], report["downlink"]):
                        d["interface_bytes"] = delta[d["interface_counter"]]
                    publish(a.output, report)
                    next_update = now + 1
                if sel.select(0.2):
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    *lines, buf = (buf + chunk).split(b"\n")
                    for line in lines:
                        observe(line.decode("ascii", "replace"), report)
        report["capture_exit"] = proc.wait(timeout=2)
        if ending is None or not report["ready"]:
            raise RuntimeError("capture failed to start or exited unexpectedly")
        report["status"] = "stopped"
    except Exception as exc:
        report.update(status="error", error=type(exc).__name__)
        raise
    finally:
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            proc.stdout.close()
        if report["status"] == "stopped":
            delta = {k: v - base[k] for k, v in counters(dev).items()}
            report["interface_delta"] = delta
            for d in (report["uplink"], report["downlink"]):
                d["interface_bytes"] = delta[d["interface_counter"]]
        report.update(ready=False, updated_unix=time.time(), elapsed_s=round(time.monotonic() - start, 3))
        publish(a.output, report)


if __name__ == "__main__":
    main()
