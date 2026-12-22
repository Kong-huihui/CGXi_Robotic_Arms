"""Run one fixed-size TCP transfer between a lab UE and the UPF. No payload is saved."""
import argparse
import hashlib
import json
import os
import socket
import time


def receive_exact(conn, size):
    buf = bytearray()
    while len(buf) < size:
        data = conn.recv(size - len(buf))
        if not data:
            raise EOFError("incomplete frame")
        buf.extend(data)
    return bytes(buf)


def measure(role, direction, ue, upf, port, nbytes, mss):
    sender = (role == "ue") == (direction == "UL")
    block = os.urandom(65536) if sender else None
    digest = hashlib.sha256()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(15)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if mss:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, mss)
        if role == "upf":
            sock.bind((upf, port))
            sock.listen(1)
            conn, peer = sock.accept()
            if peer[0] != ue:
                conn.close()
                raise ValueError("Unexpected source IP")
            start = time.monotonic()
        else:
            sock.bind((ue, 0))
            start = time.monotonic()
            sock.connect((upf, port))
            conn = sock
        with conn:
            conn.settimeout(12)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            payload_start = time.monotonic()
            if sender:
                for i in range(0, nbytes, len(block)):
                    chunk = block[:min(nbytes - i, len(block))]
                    digest.update(chunk)
                    conn.sendall(chunk)
                conn.sendall(digest.digest())
                valid = receive_exact(conn, 1) == b"Y"
            else:
                remaining = nbytes
                while remaining:
                    chunk = conn.recv(min(131072, remaining))
                    if not chunk:
                        raise EOFError("short transfer")
                    digest.update(chunk)
                    remaining -= len(chunk)
                valid = receive_exact(conn, 32) == digest.digest()
                conn.sendall(b"Y" if valid else b"N")
            elapsed = time.monotonic() - start
            payload_s = time.monotonic() - payload_start
            if not valid:
                raise ValueError("content mismatch")
            return dict(role=role, direction=direction, bytes=nbytes, seconds=elapsed,
                        data_seconds=payload_s, Mbps=nbytes * 8e-6 / elapsed, verified=valid,
                        peer=conn.getpeername()[0], mss_limit=mss)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("role", choices=("ue", "upf"))
    p.add_argument("direction", choices=("UL", "DL"))
    p.add_argument("ue")
    p.add_argument("--upf", default="10.45.0.1")
    p.add_argument("--port", type=int, default=5294)
    p.add_argument("--mib", type=int, default=32)
    p.add_argument("--mss", type=int, default=0)
    a = p.parse_args()
    if not 1 <= a.mib <= 512:
        p.error("size outside 1 to 512 MiB")
    print(json.dumps(measure(a.role, a.direction, a.ue, a.upf, a.port, a.mib * 1048576, a.mss)))
