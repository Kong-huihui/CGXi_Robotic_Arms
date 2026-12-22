"""Read-only TCP_INFO + TCP_CC_INFO for the case-owned iperf3 sockets.

Linux x86_64 only. Duplicate owned descriptors with pidfd_getfd, use getters,
then close only our duplicate. No payload I/O, shutdown, setsockopt or fallback.
Offsets are verified against the gNB installed linux/tcp.h by a separate probe.
"""
import ctypes
import os
from pathlib import Path
import platform
import re
import socket
import stat
import struct

ROOT = Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
FIELDS = {
    'state': ('B', 0), 'ca_state': ('B', 1),
    'current_retransmits': ('B', 2), 'probes': ('B', 3), 'backoff': ('B', 4),
    'options': ('B', 5), 'rto_us': ('I', 8), 'ato_us': ('I', 12),
    'snd_mss': ('I', 16), 'rcv_mss': ('I', 20), 'unacked': ('I', 24), 'sacked': ('I', 28),
    'lost': ('I', 32), 'retrans': ('I', 36),
    'last_data_sent_ms': ('I', 44), 'last_ack_sent_ms': ('I', 48),
    'last_data_recv_ms': ('I', 52), 'last_ack_recv_ms': ('I', 56),
    'pmtu': ('I', 60), 'rtt_us': ('I', 68), 'rttvar_us': ('I', 72),
    'snd_ssthresh': ('I', 76),
    'snd_cwnd': ('I', 80), 'advmss': ('I', 84), 'reordering': ('I', 88),
    'rcv_rtt_us': ('I', 92), 'rcv_space': ('I', 96), 'total_retrans': ('I', 100),
    'pacing_rate_Bps': ('Q', 104), 'max_pacing_rate_Bps': ('Q', 112), 'bytes_acked': ('Q', 120),
    'bytes_received': ('Q', 128), 'segs_out': ('I', 136), 'segs_in': ('I', 140),
    'notsent_bytes': ('I', 144), 'min_rtt_us': ('I', 148),
    'data_segs_in': ('I', 152), 'data_segs_out': ('I', 156),
    'delivery_rate_Bps': ('Q', 160), 'busy_time_us': ('Q', 168),
    'rwnd_limited_us': ('Q', 176), 'sndbuf_limited_us': ('Q', 184),
    'delivered': ('I', 192), 'delivered_ce': ('I', 196),
    'bytes_sent': ('Q', 200), 'bytes_retrans': ('Q', 208),
    'dsack_dups': ('I', 216), 'reord_seen': ('I', 220),
    'rcv_ooopack': ('I', 224), 'snd_wnd': ('I', 228),
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def identity(pid):
    proc = Path('/proc') / str(pid)
    return (int((proc / 'stat').read_text().rsplit(')', 1)[1].split()[19]),
            os.readlink(proc / 'exe'), os.readlink(proc / 'fd/1'),
            os.readlink(proc / 'ns/net'))


def duplicate_socket(pid, fd):
    pidfd = os.pidfd_open(pid, 0)
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall.restype = ctypes.c_long
        duplicate = libc.syscall(ctypes.c_long(438), ctypes.c_int(pidfd),
                                 ctypes.c_int(fd), ctypes.c_uint(0))
        if duplicate < 0:
            code = ctypes.get_errno()
            raise OSError(code, 'pidfd_getfd failed; no fallback: ' + os.strerror(code))
    finally:
        os.close(pidfd)
    try:
        return socket.socket(fileno=duplicate)
    except BaseException:
        os.close(duplicate)
        raise


def info_getters(sock):
    raw = sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 512)
    require(len(raw) >= 232, 'TCP_INFO shorter than verified snd_wnd layout')
    values = {key: struct.unpack_from('=' + fmt, raw, offset)[0]
              for key, (fmt, offset) in FIELDS.items()}
    values.update(info_length=len(raw), snd_wscale=raw[6] & 15, rcv_wscale=raw[6] >> 4,
                  congestion=sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_CONGESTION, 64).split(b'\0')[0].decode(),
                  so_sndbuf=sock.getsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF),
                  so_rcvbuf=sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF))
    values['cwnd_bytes'] = values['snd_mss'] * values['snd_cwnd']
    values['delivery_rate_app_limited'] = bool(raw[7] & 1)
    values['fastopen_client_fail'] = (raw[7] >> 1) & 3
    values['inflight_segments_proxy'] = values['unacked'] - values['sacked'] - values['lost'] + values['retrans']
    # Linux UAPI TCP_CC_INFO=26. Old/unsupported CC algorithms may return 0 bytes.
    # The getter is separate from TCP_INFO, so these are near-time, not atomic.
    try:
        cc_raw = sock.getsockopt(socket.IPPROTO_TCP, 26, 512)
        current_cc = sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_CONGESTION, 64).split(b'\0')[0].decode()
        require(current_cc == values['congestion'], 'Congestion algorithm changed during getters')
        values['cc_info_length'] = len(cc_raw)
        values['cc_info'] = parse_cc_info(current_cc, cc_raw)
    except OSError as error:
        values['cc_info_error'] = str(error)
    return values


def parse_cc_info(congestion, raw):
    if congestion != 'bbr':
        return {'available': False, 'reason': 'BBR-only decoder; other CC payloads intentionally not interpreted'}
    if len(raw) < 20:
        return {'available': False, 'reason': 'TCP_CC_INFO shorter than Linux tcp_bbr_info20'}
    lo, hi, minimum, pacing, cwnd = struct.unpack_from('=IIIII', raw)
    # v6.8 BBRv1 gain pairs are a phase proxy, not a directly exported mode.
    # Fields/mode may change with patched/distribution BBR versions.
    if pacing == cwnd == 256:
        phase = 'PROBE_RTT_candidate'
    elif pacing == cwnd == 739:
        phase = 'STARTUP_candidate'
    elif pacing == 88 and cwnd == 739:
        phase = 'DRAIN_candidate'
    elif cwnd == 512 and pacing in (192, 256, 320):
        phase = 'PROBE_BW_candidate'
    else:
        phase = 'unknown_gain_pair'
    return {'available': True, 'bandwidth_Bps': lo | (hi << 32),
            'min_rtt_us': minimum, 'pacing_gain_raw': pacing,
            'cwnd_gain_raw': cwnd, 'gain_denominator': 256,
            'phase_proxy': phase, 'mode_directly_exported': False,
            'decoder_reference': 'Linux upstream v6.8 tcp_bbr.c; running distro implementation not byte-proven'}


def tcp_info_snapshot(case, ss_text):
    require(platform.system() == 'Linux' and platform.machine() == 'x86_64', 'Verified syscall/layout is Linux x86_64 only')
    require(re.fullmatch(r'[a-z][a-z0-9_]{1,40}', case), 'Invalid case name')
    expected_output = str(ROOT / 'evidence' / (case + '-tcp-server.json'))
    result = []
    for line in ss_text.splitlines():
        if not re.search(r'\b10\.45\.0\.1:55231\s', line):
            continue
        peer = re.search(r'\s(10\.45\.\d+\.\d+):(\d+)\s+users:', line)
        owner = re.search(r'\("iperf3",pid=(\d+),fd=(\d+)\)', line)
        if not peer or not owner:
            continue
        pid, fd = map(int, owner.groups())
        record = {'pid': pid, 'fd': fd}
        try:
            before = identity(pid)
            require(before[1] == '/usr/bin/iperf3' and before[2] == expected_output,
                    'iperf executable or case-specific output mismatch')
            require(before[3] == os.readlink('/proc/self/ns/net'), 'Network namespace mismatch')
            target = os.readlink('/proc/' + str(pid) + '/fd/' + str(fd))
            match = re.fullmatch(r'socket:\[(\d+)\]', target)
            require(match is not None, 'Target is not a socket')
            inode = int(match[1])
            with duplicate_socket(pid, fd) as sock:
                descriptor = os.fstat(sock.fileno())
                require(stat.S_ISSOCK(descriptor.st_mode) and descriptor.st_ino == inode,
                        'Duplicate inode mismatch')
                require(sock.getsockopt(socket.SOL_SOCKET, 39) == socket.AF_INET,
                        'Socket is not IPv4')
                require(sock.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) == socket.SOCK_STREAM and
                        sock.getsockopt(socket.SOL_SOCKET, 38) == socket.IPPROTO_TCP,
                        'Socket is not TCP stream')
                require(sock.getsockname() == ('10.45.0.1', 55231) and
                        sock.getpeername() == (peer[1], int(peer[2])), 'Endpoint mismatch')
                require(identity(pid) == before, 'Process identity changed')
                record.update(inode=inode, start_ticks=before[0], local=list(sock.getsockname()), peer=list(sock.getpeername()),
                              **info_getters(sock))
                require(identity(pid) == before, 'Process identity changed after getters')
                require(os.readlink('/proc/' + str(pid) + '/fd/' + str(fd)) == target, 'Original FD was reused during getters')
        except (OSError, ValueError, RuntimeError) as error:
            record['error'] = type(error).__name__ + ': ' + str(error)
        result.append(record)
    return result
