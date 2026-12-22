"""Single read-only JSON snapshot of the owned gNB and UPF GTP-U sockets.

Usage on own gNB: sudo python3 gtp_socket_snapshot.py CASE
RF-off UPF-only validation: sudo python3 gtp_socket_snapshot.py --upf-only
No payload reads, sends, socket options changed, ptrace, or fallback. A pidfd
duplicate is used exclusively for identity getters and SO_RCVBUF, then closed.
"""
import argparse
import ctypes
import json
import os
from pathlib import Path
import platform
import re
import socket
import stat
import struct
import subprocess
import time

ROOT = Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
UPF_PID, UPF_START = 3162, 2151
UPF_EXE = '/opt/open5gs/bin/open5gs-upfd'
CONTAINER = 'cceffbfad76d2a7fbdad99fee88dbdea85fbc439ce1fef3e4679d6d5deb20cf4'
CONTAINER_INIT = 2520
CGROUP = '0::/system.slice/docker-' + CONTAINER + '.scope'


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def start_ticks(pid):
    return int((Path('/proc') / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()[19])


def process_identity(pid):
    proc = Path('/proc') / str(pid)
    return {'pid': pid, 'start_ticks': start_ticks(pid), 'exe': os.readlink(proc / 'exe'),
            'cwd': os.readlink(proc / 'cwd'), 'netns': os.readlink(proc / 'ns/net')}


def same_process(identity):
    require(process_identity(identity['pid']) == {k: identity[k] for k in ('pid', 'start_ticks', 'exe', 'cwd', 'netns')},
            'Process identity changed during snapshot')


def gnb_identity(session):
    require(re.fullmatch(r'[A-Za-z0-9_-]+', session) is not None, 'Invalid case name')
    work = ROOT / 'private' / session
    pid = int((work / 'radio.pid').read_text())
    info = process_identity(pid)
    if info['exe'] == str(ROOT / 'reference-gnb/build-reference/nr-softmodem'):
        from reference_gnb_live import verify_live
        proof=verify_live(ROOT,work)
        require(proof['pid']==pid and proof['start_ticks']==info['start_ticks'], 'Reference PID generation changed')
    else:
        require(info['exe'] == str(ROOT / 'ran/build-dpdkrf/nr-softmodem'), 'Owned gNB executable mismatch')
    require(Path(info['cwd']).resolve() == work.resolve(), 'Owned gNB case cwd mismatch')
    require(info['netns'] == os.readlink('/proc/1/ns/net'), 'Expected gNB host net namespace')
    return info


def upf_identity():
    info = process_identity(UPF_PID)
    require(info['start_ticks'] == UPF_START and info['exe'] == UPF_EXE, 'Known UPF PID/start/executable mismatch')
    proc = Path('/proc') / str(UPF_PID)
    require((proc / 'cgroup').read_text().strip() == CGROUP, 'UPF known Docker membership changed')
    require((Path('/proc') / str(CONTAINER_INIT) / 'cgroup').read_text().strip() == CGROUP, 'Container init membership changed')
    result = subprocess.run(['docker', 'inspect', '--format',
                             '{{.Id}} {{.Name}} {{.State.Pid}} {{.State.Running}} {{.HostConfig.NetworkMode}}',
                             CONTAINER], capture_output=True, text=True, timeout=5, check=True)
    require(result.stdout.strip().split() == [CONTAINER, '/oranlab-open5gs-5gc', str(CONTAINER_INIT), 'true', 'host'],
            'Known lab Docker container identity changed')
    hostnet = os.readlink('/proc/1/ns/net')
    require(info['netns'] == hostnet == os.readlink('/proc/self/ns/net') == os.readlink('/proc/2520/ns/net'),
            'UPF/helper/container must share host net namespace')
    require(os.readlink(proc / 'ns/pid') == os.readlink('/proc/2520/ns/pid'), 'UPF PID namespace differs from Docker init')
    exe = os.stat(proc / 'exe')
    root_exe = os.stat(proc / 'root' / UPF_EXE.lstrip('/'))
    require((exe.st_dev, exe.st_ino) == (root_exe.st_dev, root_exe.st_ino), 'UPF executable does not match container root')
    info['container_id'] = CONTAINER
    return info


def endpoint(text, family):
    address, port = text.rsplit(':', 1)
    if family == socket.AF_INET:
        packed = bytes.fromhex(address)[::-1]
    else:
        packed = struct.pack('=4I', *(int(address[i:i+8], 16) for i in range(0, 32, 8)))
    return [socket.inet_ntop(family, packed), int(port, 16)]


def owned_gtp_rows(identity, upf=False):
    proc = Path('/proc') / str(identity['pid'])
    owned = {}
    for fd_path in (proc / 'fd').iterdir():
        try:
            match = re.fullmatch(r'socket:\[(\d+)\]', os.readlink(fd_path))
        except FileNotFoundError:
            continue
        if match:
            owned.setdefault(int(match[1]), []).append(int(fd_path.name))
    rows = []
    for filename, family in (('udp', socket.AF_INET), ('udp6', socket.AF_INET6)):
        for line in (proc / 'net' / filename).read_text().splitlines()[1:]:
            fields = line.split()
            if len(fields) < 13 or int(fields[9]) not in owned:
                continue  # Never retain/report another process's UDP endpoints.
            local = endpoint(fields[1], family)
            if local[1] != 2152 or (upf and local != ['127.0.0.7', 2152]):
                continue
            inode = int(fields[9])
            for fd in owned[inode]:
                tx, rx = (int(x, 16) for x in fields[4].split(':'))
                rows.append({'fd': fd, 'inode': inode, 'local': local, 'family': family,
                             'tx_queue_bytes': tx, 'rx_queue_bytes': rx, 'drops': int(fields[12])})
    require(bool(rows), 'No owned UDP2152 socket found')
    if upf:
        require(len(rows) == 1 and rows[0]['fd'] == 8 and rows[0]['inode'] == 17127, 'Known UPF GTP socket changed')
    return rows


def read_rcvbuf(identity, row):
    require(platform.system() == 'Linux' and platform.machine() == 'x86_64', 'pidfd_getfd syscall438 verified only on Linux x86_64')
    same_process(identity)
    pid = identity['pid']
    require(os.readlink('/proc/' + str(pid) + '/fd/' + str(row['fd'])) == 'socket:[' + str(row['inode']) + ']',
            'Owned target descriptor changed')
    pidfd = os.pidfd_open(pid, 0)
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall.restype = ctypes.c_long
        duplicate = libc.syscall(ctypes.c_long(438), ctypes.c_int(pidfd), ctypes.c_int(row['fd']), ctypes.c_uint(0))
        if duplicate < 0:
            code = ctypes.get_errno()
            raise OSError(code, 'pidfd_getfd denied; no fallback: ' + os.strerror(code))
    finally:
        os.close(pidfd)
    try:
        sock = socket.socket(fileno=duplicate)
    except BaseException:
        os.close(duplicate)
        raise
    try:
        descriptor = os.fstat(sock.fileno())
        require(stat.S_ISSOCK(descriptor.st_mode) and descriptor.st_ino == row['inode'], 'Duplicate socket inode mismatch')
        require(sock.getsockopt(socket.SOL_SOCKET, 39) == row['family'], 'Socket domain mismatch')
        require(sock.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) == socket.SOCK_DGRAM, 'Not datagram socket')
        require(sock.getsockopt(socket.SOL_SOCKET, 38) == socket.IPPROTO_UDP, 'Not UDP socket')
        require(list(sock.getsockname()[:2]) == row['local'], 'Socket endpoint mismatch')
        same_process(identity)
        return sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
    finally:
        sock.close()  # Only our duplicate; never shutdown the original socket.


def snapshot(identity, upf=False):
    rows = owned_gtp_rows(identity, upf)
    for row in rows:
        row['so_rcvbuf_bytes'] = read_rcvbuf(identity, row)
    same_process(identity)
    return {**identity, 'sockets': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('session', nargs='?')
    parser.add_argument('--upf-only', action='store_true', help='Read-only RF-off UPF validation; no gNB lookup')
    args = parser.parse_args()
    try:
        require(os.geteuid() == 0, 'Root required for identity and pidfd getters')
        require(bool(args.session) != args.upf_only, 'Provide either CASE or --upf-only')
        output = {'status': 'ok', 'unix': time.time(), 'session': args.session, 'read_only': True}
        if args.session:
            output['gnb'] = snapshot(gnb_identity(args.session))
        output['upf'] = snapshot(upf_identity(), upf=True)
        output['completed_unix'] = time.time()
    except BaseException as error:
        output = {'status': 'failed', 'unix': time.time(), 'read_only': True,
                  'error': type(error).__name__ + ': ' + str(error), 'no_fallback_attempted': True}
        print(json.dumps(output), flush=True)
        raise SystemExit(2)
    print(json.dumps(output), flush=True)


if __name__ == '__main__':
    main()
