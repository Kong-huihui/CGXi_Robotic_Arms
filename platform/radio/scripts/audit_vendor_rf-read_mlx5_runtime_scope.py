"""Read only registered own-gNB MLX5 fields; no attach, signals, writes or calls.

Run through sudo Python on the gNB while a named owned case is alive. Offsets are
bound to the exact installed ELF hashes and disassembly collected in
mlx5_counter_scope/. Reading /proc/PID/mem does not stop the target. No arbitrary
memory is dumped: only public ethdev identity and the reviewed PMD fields.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import struct
import time

ROOT = Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
PMD_SHA = 'a871c8df66badf14d215ba6fca109ec42a5b0cbb9fb27096d60e248dc5d6e1a0'
ETH_SHA = '20d55425520b944984b4cbee35d388294f9756344811bb1fe4252c1f25232643'
# Actual installed PMD mlx5_txpp_start: e8079->dev.data+0x38,
# e807d->data.dev_private+0x60, e8081->priv.config.tx_pp+0x1d5c,
# e8090->priv.txpp_en at byte0x746 bit3.
# Actual mlx5_os_read_dev_stat f3e64 loads priv.q_counters+0x1e78;
# f3fd8 invokes DevX query when non-NULL and counter='out_of_buffer'.
# The next source struct member is uint32_t counter_set_id (+0x1e80).
# Actual ETHDEV dynsym rte_eth_devices = 0x27440 (DPDK_21).


def inspect(case):
    assert re.fullmatch(r'[a-zA-Z0-9_-]{1,60}', case), 'invalid case'
    work = ROOT/'private'/case
    pid = int((work/'radio.pid').read_text().strip())
    proc = Path('/proc')/str(pid)
    exe = ROOT/'ran/build-dpdkrf/nr-softmodem'

    def identity():
        raw = (proc/'stat').read_text()
        start = int(raw[raw.rfind(')')+2:].split()[19])
        assert (proc/'exe').resolve() == exe, 'unexpected modem executable'
        assert (proc/'cwd').resolve() == work, 'case cwd mismatch'
        cmd = (proc/'cmdline').read_bytes().split(b'\0')
        assert str(work/'run.conf').encode() in cmd, 'case config mismatch'
        assert int((work/'radio.pid').read_text().strip()) == pid, 'PID file changed'
        return start

    start = identity()
    maps = []
    for line in (proc/'maps').read_text().splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) != 6:
            continue
        low, high = [int(x, 16) for x in fields[0].split('-')]
        maps.append((low, high, fields[1], int(fields[2], 16), fields[5]))

    def lib(name, expected):
        path = (ROOT/'deps-haswell/lib'/name).resolve()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, 'ELF changed: '+name
        rows = [r for r in maps if r[4] == str(path)]
        assert rows, 'expected ELF not mapped: '+name
        bases = {low-off for low, _, _, off, _ in rows}
        # PT_LOAD p_vaddr-offset need not stay zero for all ELF mappings. The
        # header segment is the authoritative load bias for these pinned ELFs.
        headers = [r for r in rows if r[3] == 0]
        assert len(headers) == 1, 'ambiguous ELF base'
        return headers[0][0]

    lib('librte_net_mlx5.so.21', PMD_SHA)
    ethbase = lib('librte_ethdev.so.21', ETH_SHA)
    fd = os.open(proc/'mem', os.O_RDONLY)
    try:
        def read(addr, fmt):
            count = struct.calcsize(fmt)
            data = os.pread(fd, count, addr)
            assert len(data) == count, 'short memory read'
            return struct.unpack(fmt, data)[0]
        dev = ethbase+0x27440  # port0 only
        data = read(dev+0x38, '<Q')
        name = os.pread(fd, 64, data).split(b'\0', 1)[0].decode('ascii')
        assert name == '0000:05:00.0', 'wrong DPDK port0'
        priv = read(data+0x60, '<Q')
        assert read(priv, '<Q') == data, 'private/data backlink mismatch'
        fields = {
            'device_name': name,
            'nb_rx_queues': read(data+0x50, '<H'),
            'nb_tx_queues': read(data+0x52, '<H'),
            'dev_port': read(priv+0x10, '<I'),
            'q_counters_nonnull': bool(read(priv+0x1e78, '<Q')),
            'counter_set_id': read(priv+0x1e80, '<I'),
            'config_tx_pp': read(priv+0x1d5c, '<i'),
            'txpp_en': bool(read(priv+0x746, '<B') & 8),
        }
        assert fields['nb_rx_queues'] == fields['nb_tx_queues'] == 1, 'unexpected queue topology'
        assert fields['dev_port'] == 1, 'unexpected physical port index'
        # A repeated read protects against teardown/reinitialization, not a
        # formal lock-free snapshot of the whole process.
        assert fields['q_counters_nonnull'] == bool(read(priv+0x1e78, '<Q'))
    finally:
        os.close(fd)

    def sysfs():
        return {str(p): int(p.read_text()) for p in
                Path('/sys/class/infiniband').glob('*/ports/*/hw_counters/out_of_buffer')}

    result = {'schema': 1, 'case': case, 'pid': pid, 'start_ticks': start,
              'unix': time.time(), 'fields': fields,
              'pmd_sha256': PMD_SHA, 'ethdev_sha256': ETH_SHA,
              'sysfs_before': sysfs()}
    s = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    s.settimeout(3)
    try:
        s.connect('/var/run/dpdk/own-gnb/dpdk_telemetry.v2')
        hello = json.loads(s.recv(65536))
        assert hello['pid'] == pid, 'telemetry PID mismatch'
        result['telemetry_pid'] = hello['pid']
        for command, key in [('/ethdev/stats,0', 'stats'), ('/ethdev/xstats,0', 'xstats')]:
            s.send(command.encode())
            result[key] = json.loads(s.recv(65536))
    finally:
        s.close()
    result['sysfs_after'] = sysfs()
    assert identity() == start, 'process identity changed'
    result['branch'] = ('dedicated_DevX_counter_set' if fields['q_counters_nonnull']
                        else 'sysfs_kernel_global_fallback')
    result['read_only_no_attach'] = True
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('case')
    args = parser.parse_args()
    print(json.dumps(inspect(args.case), indent=2))
