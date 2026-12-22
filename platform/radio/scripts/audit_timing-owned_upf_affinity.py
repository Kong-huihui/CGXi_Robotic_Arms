"""Inspect (default) or reversibly pin the one verified lab UPF epoll worker.

No service restart, scheduler change, socket change, or other process mutation.
Run on gNB as root. Example after review:
  python3 owned_upf_affinity.py apply --state PRIVATE/CASE/upf-affinity.json
  python3 owned_upf_affinity.py restore --state PRIVATE/CASE/upf-affinity.json
Constants intentionally reject a restarted service or a different container.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
PID, PROCESS_START, TID, THREAD_START = 3162, 2151, 3164, 2154
EXE = '/opt/open5gs/bin/open5gs-upfd'
COMM = 'open5gs-upfd'
CONTAINER = 'cceffbfad76d2a7fbdad99fee88dbdea85fbc439ce1fef3e4679d6d5deb20cf4'
CONTAINER_NAME = '/oranlab-open5gs-5gc'
CONTAINER_INIT = 2520
CGROUP = '0::/system.slice/docker-' + CONTAINER + '.scope'
PROC = Path('/proc') / str(PID)
TASK = PROC / 'task' / str(TID)


def start_ticks(path):
    return int((path / 'stat').read_text().rsplit(')', 1)[1].split()[19])


def inspect():
    assert os.geteuid() == 0, 'Root required for complete namespace identity checks'
    assert str((PROC / 'exe').resolve()) == EXE
    assert start_ticks(PROC) == PROCESS_START
    assert start_ticks(TASK) == THREAD_START
    assert (TASK / 'comm').read_text().strip() == COMM
    assert (PROC / 'cgroup').read_text().strip() == CGROUP
    assert (Path('/proc') / str(CONTAINER_INIT) / 'cgroup').read_text().strip() == CGROUP
    netns = os.readlink(PROC / 'ns/net')
    assert netns == os.readlink('/proc/1/ns/net'), 'Expected host networking'
    result = subprocess.run(
        ['docker', 'inspect', '--format',
         '{{.Id}} {{.Name}} {{.State.Pid}} {{.HostConfig.NetworkMode}}', CONTAINER],
        capture_output=True, text=True, check=True, timeout=5)
    assert result.stdout.strip().split() == [CONTAINER, CONTAINER_NAME, str(CONTAINER_INIT), 'host']
    policy = os.sched_getscheduler(TID)
    priority = os.sched_getparam(TID).sched_priority
    assert policy == os.SCHED_OTHER and priority == 0
    # Existing exact descriptor is a further guard tying this process to N3 GTP-U.
    assert os.readlink(PROC / 'fd/8') == 'socket:[17127]'
    sockets = []
    for family in ('udp', 'udp6'):
        for line in (PROC / 'net' / family).read_text().splitlines()[1:]:
            fields = line.split()
            if len(fields) > 12 and fields[9] == '17127':
                assert int(fields[1].rsplit(':', 1)[1], 16) == 2152
                sockets.append({'family': family, 'fd': 8, 'inode': 17127,
                                'local': fields[1], 'drops': int(fields[12]),
                                'queues_hex': fields[4]})
    assert len(sockets) == 1
    stat = (TASK / 'stat').read_text().rsplit(')', 1)[1].split()
    return {'pid': PID, 'process_start_ticks': PROCESS_START, 'exe': EXE,
            'tid': TID, 'thread_start_ticks': THREAD_START, 'comm': COMM,
            'container_id': CONTAINER, 'container_name': CONTAINER_NAME,
            'container_init': CONTAINER_INIT, 'cgroup': CGROUP,
            'netns': netns, 'policy': policy, 'priority': priority,
            'affinity': sorted(os.sched_getaffinity(TID)),
            'cpu': int(stat[36]), 'state': stat[0],
            'wchan': (TASK / 'wchan').read_text().strip(),
            'schedstat': [int(x) for x in (TASK / 'schedstat').read_text().split()],
            'owned_udp_socket': sockets[0], 'wall_unix': time.time()}


def same_identity(before, now):
    for key in ('pid', 'process_start_ticks', 'exe', 'tid', 'thread_start_ticks',
                'comm', 'container_id', 'container_name', 'container_init',
                'cgroup', 'netns', 'policy', 'priority'):
        assert before[key] == now[key], ('Identity changed', key)


def write_state(path, data):
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, indent=2)
        stream.write('\n')
    os.replace(temporary, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('inspect', 'apply', 'restore'), nargs='?', default='inspect')
    parser.add_argument('--state', type=Path, default=ROOT / 'private/upf-affinity-3162-2151.json')
    args = parser.parse_args()
    current = inspect()
    if args.action == 'inspect':
        print(json.dumps(current, indent=2))
        return
    state_path = args.state.resolve()
    assert state_path.is_relative_to((ROOT / 'private').resolve())
    assert state_path.parent.is_dir(), 'Use an existing owned private session directory'
    if args.action == 'apply':
        assert not state_path.exists(), 'Use a fresh state file for each isolated comparison'
        assert current['affinity'] == list(range(32)), 'Expected original worker mask 0-31'
        # Observe its known epoll receive wait before changing this exact worker.
        for _ in range(20):
            if (TASK / 'wchan').read_text().strip() == 'ep_poll':
                break
            time.sleep(.01)
        else:
            raise AssertionError('Could not verify epoll worker in bounded 200ms observation')
        current = inspect()
        data = {'before': current, 'requested_affinity': [6], 'created_unix': time.time()}
        with state_path.open('x', encoding='utf-8') as stream:
            json.dump(data, stream, indent=2)
            stream.write('\n')
        try:
            same_identity(current, inspect())
            os.sched_setaffinity(TID, {6})
            data['after'] = inspect()
            same_identity(current, data['after'])
            assert data['after']['affinity'] == [6]
            write_state(state_path, data)
        except BaseException:
            now = inspect()
            same_identity(current, now)
            os.sched_setaffinity(TID, set(current['affinity']))
            data['rolled_back_unix'] = time.time()
            write_state(state_path, data)
            raise
    else:
        data = json.loads(state_path.read_text())
        before = data['before']
        same_identity(before, current)
        assert before['affinity'] == list(range(32))
        assert current['affinity'] == [6], 'Unexpected current affinity; refusing to overwrite another change'
        os.sched_setaffinity(TID, set(before['affinity']))
        data['restored'] = inspect()
        assert data['restored']['affinity'] == before['affinity']
        data['restored_unix'] = time.time()
        write_state(state_path, data)
    print(json.dumps(data, indent=2))


if __name__ == '__main__':
    main()
