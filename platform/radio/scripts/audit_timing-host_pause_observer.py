"""Bounded, read-only Linux observer for one owned gNB session.

Run over an already-open SSH channel BEFORE RF starts. No RF/process control,
ptrace attach, global sysctl changes, disk output, or target-thread mutation.
Only this observer changes its own policy/affinity/nice. Results stay in memory
until the target exits or the time bound expires, then go to stdout as JSONL.
"""
import argparse
import collections
import json
import os
from pathlib import Path
import platform
import re
import struct
import time


ROOT = Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
FAST_NAMES = {'lcore-worker-4', 'L1_tx_thread', 'ru_thread'}
SLOW_NAMES = {'L1_rx_thread', 'MAC_STATS', 'L1_stats', 'RLC queue',
              'PDCP data ind', 'pdcp_timer', 'nr-softmodem'}


def cpu_set(text):
    cpus = set()
    for piece in text.strip().split(','):
        if not piece:
            continue
        ends = [int(x) for x in piece.split('-')]
        cpus.update(range(ends[0], ends[-1] + 1))
    return cpus


def text(path):
    try:
        return path.read_text().strip()
    except (OSError, ValueError):
        return None


def stat(path):
    value = text(path / 'stat')
    if not value:
        return None
    fields = value.rsplit(')', 1)[1].split()
    return {'state': fields[0], 'cpu': int(fields[36]),
            'ticks': int(fields[11]) + int(fields[12]),
            'start_ticks': int(fields[19])}


def stdio_locks(proc):
    """Identify only glibc x86-64 stdout/stderr FILE locks, without stopping it.

    Reads exported ELF symbol metadata and 144 bytes of each known FILE object.
    Validates FILE magic and fd before using the ABI-specific _lock offset.
    Does not read application buffers, unrelated memory, or target stack.
    Failure is returned as unknown; it never falls back to ptrace/gdb.
    """
    if platform.machine() != 'x86_64':
        return {'status': 'unsupported_arch'}
    try:
        maps = (proc / 'maps').read_text().splitlines()
        candidates = [line.split(maxsplit=5) for line in maps
                      if line.endswith('/libc.so.6')]
        mapping = next(v for v in candidates if int(v[2], 16) == 0)
        base = int(mapping[0].split('-')[0], 16)
        elf = Path(mapping[5]).read_bytes()
        assert elf[:6] == b'\x7fELF\x02\x01'
        shoff = struct.unpack_from('<Q', elf, 40)[0]
        shentsize, shnum = struct.unpack_from('<HH', elf, 58)
        sections = [struct.unpack_from('<IIQQQQIIQQ', elf, shoff + i * shentsize)
                    for i in range(shnum)]
        symbols = {}
        wanted = {'_IO_2_1_stdout_': 1, '_IO_2_1_stderr_': 2}
        for sec in sections:
            if sec[1] != 11:  # SHT_DYNSYM
                continue
            strings = sections[sec[6]]
            strings = elf[strings[4]:strings[4] + strings[5]]
            for offset in range(sec[4], sec[4] + sec[5], sec[9]):
                name, _, _, _, value, _ = struct.unpack_from('<IBBHQQ', elf, offset)
                name = strings[name:strings.find(b'\0', name)].decode(errors='replace')
                if name in wanted:
                    symbols[name] = base + value
        result = {'status': 'ok', 'libc': mapping[5], 'locks': {}}
        descriptor = os.open(proc / 'mem', os.O_RDONLY)
        try:
            for name, expected_fd in wanted.items():
                raw = os.pread(descriptor, 144, symbols[name])
                assert len(raw) == 144
                flags = struct.unpack_from('<I', raw, 0)[0]
                fileno = struct.unpack_from('<i', raw, 112)[0]
                lock = struct.unpack_from('<Q', raw, 136)[0]
                assert flags & 0xffff0000 == 0xfbad0000 and fileno == expected_fd
                assert lock > 4096 and lock % 4 == 0
                assert any(int(v.split()[0].split('-')[0], 16) <= lock <
                           int(v.split()[0].split('-')[1], 16) for v in maps)
                result['locks'][hex(lock)] = 'stdout' if expected_fd == 1 else 'stderr'
        finally:
            os.close(descriptor)
        return result
    except (OSError, ValueError, AssertionError, KeyError, StopIteration, struct.error) as exc:
        return {'status': 'unknown', 'reason': type(exc).__name__}


def syscall_state(task, lock_labels):
    raw = text(task / 'syscall')
    result = {}
    if raw:
        fields = raw.split()
        try:
            number = int(fields[0])
            result['syscall'] = number
            if len(fields) >= 2 and number in (1, 20, 18, 202, 449):
                arg0 = int(fields[1], 0)
                result['arg0'] = hex(arg0) if number in (202, 449) else arg0
                if number == 202:
                    operation = int(fields[2], 0) & 127
                    result['futex_op'] = operation
                    if operation in (0, 6, 9, 11, 13):
                        result['blocked_on'] = lock_labels.get(hex(arg0), 'other_futex')
                elif number in (1, 20, 18):
                    result['blocked_on'] = {1: 'stdout_write', 2: 'stderr_write'}.get(arg0, 'other_write')
        except ValueError:
            result['syscall'] = fields[0]  # "running"
    wchan = text(task / 'wchan')
    if wchan and wchan != '0':
        result['wchan'] = wchan
    return result


def context_switches(task):
    status = text(task / 'status') or ''
    return {name: int(value) for name, value in
            re.findall(r'^(nonvoluntary_ctxt_switches|voluntary_ctxt_switches):\s*(\d+)', status, re.M)}


def irq_snapshot(cpu=4):
    result = {}
    for filename in ('interrupts', 'softirqs'):
        lines = (text(Path('/proc') / filename) or '').splitlines()
        if not lines:
            continue
        labels = lines[0].split()
        if 'CPU' + str(cpu) not in labels:
            continue
        col = labels.index('CPU' + str(cpu))
        for line in lines[1:]:
            pieces = line.split()
            if len(pieces) > col + 1 and pieces[col + 1].isdigit():
                value = int(pieces[col + 1])
                if value:
                    result[filename + ':' + pieces[0].rstrip(':')] = value
    return result


def discover(proc, known):
    for path in (proc / 'task').iterdir():
        tid = int(path.name)
        name = text(path / 'comm')
        if not name:
            continue
        fast = name in FAST_NAMES
        if not (fast or name in SLOW_NAMES or name.startswith('Tpool') or 'log' in name.lower()):
            continue
        state = stat(path)
        if not state:
            continue
        try:
            known[tid] = {'name': name, 'fast': fast, 'start_ticks': state['start_ticks'],
                          'policy': os.sched_getscheduler(tid),
                          'priority': os.sched_getparam(tid).sched_priority,
                          'affinity': sorted(os.sched_getaffinity(tid))}
        except ProcessLookupError:
            continue


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('session')
    parser.add_argument('--seconds', type=int, default=120)
    parser.add_argument('--wait-seconds', type=int, default=90)
    parser.add_argument('--interval-ms', type=int, default=10)
    parser.add_argument('--no-stdio-locks', action='store_true')
    args = parser.parse_args()
    assert re.fullmatch(r'[A-Za-z0-9_-]+', args.session)
    assert 1 <= args.seconds <= 300 and 1 <= args.wait_seconds <= 180
    assert 10 <= args.interval_ms <= 100
    work = ROOT / 'private' / args.session
    os.sched_setscheduler(0, os.SCHED_OTHER, os.sched_param(0))
    os.nice(19 - os.getpriority(os.PRIO_PROCESS, 0))
    isolated = cpu_set(text(Path('/sys/devices/system/cpu/isolated')) or '')
    allowed = os.sched_getaffinity(0) - isolated
    preferred = allowed & {0, 1}
    observer_cpus = preferred or set(sorted(allowed)[:2])
    assert observer_cpus, 'No non-isolated CPU available for observer'
    os.sched_setaffinity(0, observer_cpus)
    metadata = {'type': 'ready_wait', 'session': args.session,
                'observer_pid': os.getpid(), 'observer_cpus': sorted(observer_cpus),
                'observer_policy': os.sched_getscheduler(0), 'observer_nice': os.getpriority(os.PRIO_PROCESS, 0),
                'interval_ms': args.interval_ms, 'slow_interval_ms': 100,
                'max_seconds': args.seconds, 'wall_ns': time.time_ns(), 'mono_ns': time.monotonic_ns(),
                'boot_id': text(Path('/proc/sys/kernel/random/boot_id')),
                'sched_schedstats': text(Path('/proc/sys/kernel/sched_schedstats'))}
    print(json.dumps(metadata), flush=True)
    waiting = time.monotonic()
    while True:
        try:
            pid = int((work / 'radio.pid').read_text())
            proc = Path('/proc') / str(pid)
            assert (proc / 'exe').resolve().name == 'nr-softmodem'
            assert (proc / 'cwd').resolve() == work.resolve()
            initial = stat(proc)
            assert initial
            break
        except (OSError, ValueError, AssertionError):
            if time.monotonic() - waiting >= args.wait_seconds:
                print(json.dumps({'type': 'end', 'reason': 'target_wait_timeout'}), flush=True)
                return
            time.sleep(0.1)
    started_ticks = initial['start_ticks']
    locks = {'status': 'disabled'} if args.no_stdio_locks else stdio_locks(proc)
    labels = locks.get('locks', {})
    print(json.dumps({'type': 'target_attached', 'pid': pid,
                      'process_start_ticks': started_ticks, 'mono_ns': time.monotonic_ns(),
                      'wall_ns': time.time_ns(), 'stdio_status': locks['status']}), flush=True)
    tasks, previous, records, events = {}, {}, [], []
    started = time.monotonic_ns()
    next_tick, next_slow, next_inventory = started, started, started
    next_irq, next_log = started, started
    interval_ns = args.interval_ms * 1000000
    irq_previous = irq_snapshot()
    log_offset, log_carry = 0, b''
    skipped = 0
    reason = 'duration_bound'
    cpu_begin = time.process_time_ns()
    while time.monotonic_ns() - started < args.seconds * 1000000000:
        tick = time.monotonic_ns()
        slow = tick >= next_slow
        if tick >= next_inventory:
            current = stat(proc)
            if not current or current['start_ticks'] != started_ticks:
                reason = 'target_exit_or_reuse'
                break
            discover(proc, tasks)
            next_inventory = tick + 1000000000
        if slow:
            next_slow = tick + 100000000
        for tid, info in list(tasks.items()):
            if not (info['fast'] or slow):
                continue
            task = proc / 'task' / str(tid)
            state = stat(task)
            if not state or state['start_ticks'] != info['start_ticks']:
                continue
            values = (text(task / 'schedstat') or '').split()
            runtime = int(values[0]) if len(values) >= 3 else None
            runqueue = int(values[1]) if len(values) >= 3 else None
            slices = int(values[2]) if len(values) >= 3 else None
            row = {'t_ns': tick - started, 'tid': tid, 's': state['state'], 'cpu': state['cpu'],
                   'runtime_ns': runtime, 'runqueue_ns': runqueue, 'slices': slices}
            old = previous.get(tid)
            if old and runtime is not None:
                row['runtime_delta_ns'] = runtime - old['runtime_ns']
                row['sample_delta_ns'] = tick - old['tick']
            # Always inspect poll; other threads only while sleeping/stalled or 100ms tick.
            if info['name'] == 'lcore-worker-4' or state['state'] != 'R' or slow or row.get('runtime_delta_ns') == 0:
                row.update(syscall_state(task, labels))
            if slow:
                row.update(context_switches(task))
            records.append(row)
            if runtime is not None:
                previous[tid] = {'runtime_ns': runtime, 'tick': tick}
        if tick >= next_irq:
            irq_now = irq_snapshot()
            changes = {k: v - irq_previous.get(k, v) for k, v in irq_now.items()
                       if v != irq_previous.get(k, v)}
            events.append({'type': 'irq_delta_cpu4', 't_ns': tick - started, 'counts': changes})
            irq_previous = irq_now
            next_irq = tick + 1000000000
        if tick >= next_log:
            next_log = tick + 100000000
            try:
                with (work / 'radio.log').open('rb') as stream:
                    stream.seek(log_offset)
                    chunk = stream.read(65536)
                    old_offset = log_offset
                    log_offset = stream.tell()
                raw = log_carry + chunk
                lines = raw.split(b'\n')
                log_carry = lines.pop()[-8192:]
                counts = collections.Counter()
                extrema = {}
                for line in lines:
                    if b'rx SN error' in line:
                        counts['rx_sn_error'] += 1
                    if b'error: txaddr_offset' in line or b'error: timestamp' in line:
                        counts['tx_bounds_error'] += 1
                    if b'DPDKRF_TX_MARGIN' in line:
                        match = re.search(rb'late=(\d+).*min_samples=(-?\d+)', line)
                        if match and int(match[1]):
                            counts['tx_late_calls'] += int(match[1])
                            extrema['min_tx_samples'] = min(extrema.get('min_tx_samples', 0), int(match[2]))
                    if b'DPDKRF_POLL_DIAG' in line:
                        match = re.search(rb'nonempty_gap_max_us=([0-9.]+)', line)
                        if match:
                            extrema['poll_gap_max_us'] = max(extrema.get('poll_gap_max_us', 0), float(match[1]))
                if counts or extrema:
                    events.append({'type': 'log_window', 't_ns': tick - started, 'byte_from': old_offset,
                                   'byte_to': log_offset, 'counts': dict(counts), 'extrema': extrema})
            except OSError:
                pass
        if len(records) > 180000:
            reason = 'record_bound'
            break
        next_tick += interval_ns
        now = time.monotonic_ns()
        if now > next_tick:
            skipped += (now - next_tick) // interval_ns + 1
            next_tick = now + interval_ns
        time.sleep(max(0, next_tick - time.monotonic_ns()) / 1e9)
    end = time.monotonic_ns()
    print(json.dumps({'type': 'capture_metadata', 'pid': pid, 'process_start_ticks': started_ticks,
                      'start_mono_ns': started, 'end_mono_ns': end, 'stdio': locks,
                      'tasks': tasks, 'observer_cpu_seconds': (time.process_time_ns() - cpu_begin) / 1e9,
                      'duration_seconds': (end - started) / 1e9, 'missed_sampling_ticks': skipped,
                      'reason': reason, 'records': len(records), 'events': len(events)}))
    for index in range(0, len(records), 256):
        print(json.dumps({'type': 'samples', 'rows': records[index:index + 256]}, separators=(',', ':')))
    for event in events:
        print(json.dumps(event, separators=(',', ':')))
    print(json.dumps({'type': 'end', 'reason': reason, 'wall_ns': time.time_ns(), 'mono_ns': time.monotonic_ns()}), flush=True)


if __name__ == '__main__':
    main()
