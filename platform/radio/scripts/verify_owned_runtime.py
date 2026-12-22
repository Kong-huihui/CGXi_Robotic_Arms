"""Read-only verification of actual worker count and DPDK library selection.

Run on either owned host as root:
  python3 verify_owned_runtime.py ue SESSION --pcore-workers --haswell
  python3 verify_owned_runtime.py gnb --preflight
No RF process is created, stopped, or tuned. --preflight runs ldd only.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess

p = argparse.ArgumentParser()
p.add_argument('role', choices=['gnb', 'ue'])
p.add_argument('session', nargs='?')
p.add_argument('--pcore-workers', action='store_true')
p.add_argument('--haswell', action='store_true')
p.add_argument('--preflight', action='store_true')
a = p.parse_args()
root = Path('/home/yuzhuo' if a.role == 'gnb' else '/home/kong') / 'fix_oran/hardware_migration_20261113'
prefix = root / 'deps-haswell'
errors = []
record = {'role': a.role, 'mode': 'preflight' if a.preflight else 'live', 'errors': errors}

def check(condition, message):
    if not condition:
        errors.append(message)

def in_prefix(path):
    return Path(path).resolve().is_relative_to(prefix.resolve())

if a.preflight:
    check(a.session is None, 'Do not specify a live session with --preflight')
    adapter = root / 'ran/build-dpdkrf/liboai_dpdkrfdevif.so'
    driver = root / ('driver-source/OAI_IF' if a.role == 'gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF')
    env = os.environ.copy()
    env['LD_LIBRARY_PATH'] = ':'.join(map(str, [adapter.parent, prefix/'lib', driver, root/'deps/lib']))
    result = subprocess.run(['ldd', str(adapter)], env=env, text=True, capture_output=True)
    record['ld_library_path'] = env['LD_LIBRARY_PATH']
    record['ldd'] = result.stdout
    check(result.returncode == 0 and 'not found' not in result.stdout, 'ldd failed or has missing libraries')
    resolved = dict(re.findall(r'^\s*(librte_\S+)\s+=>\s+(\S+)', result.stdout, re.M))
    check(any(name.startswith('librte_eal.so') for name in resolved), 'ldd did not resolve DPDK EAL')
    for name, path in resolved.items():
        check(in_prefix(path), f'{name} resolves outside Haswell prefix: {path}')
    record['resolved_dpdk_libraries'] = resolved
    eal = prefix/'lib/librte_eal.so.21'
    check(eal.is_file(), 'Haswell librte_eal.so.21 missing')
    if eal.is_file():
        data = eal.read_bytes()
        marker = b'DPDK_PLUGIN_PATH='
        at = data.find(marker)
        check(at >= 0, 'EAL embedded PMD path marker not found')
        if at >= 0:
            plugin_path = data[at+len(marker):].split(b'\0', 1)[0].decode()
            record['embedded_pmd_path'] = plugin_path
            check(in_prefix(plugin_path), 'EAL PMD path is outside Haswell prefix')
            check(Path(plugin_path).is_dir(), 'Embedded PMD directory is missing')
    for name in ['librte_net_mlx5.so.21' if a.role == 'gnb' else 'librte_net_ixgbe.so.21']:
        check((prefix/'lib'/name).is_file(), f'Required PMD missing: {name}')
else:
    assert a.session and re.fullmatch('[A-Za-z0-9_-]+', a.session), 'Valid session required'
    work = root/'private'/a.session
    pid = int((work/'radio.pid').read_text())
    proc = Path('/proc')/str(pid)
    exe = 'nr-softmodem' if a.role == 'gnb' else 'nr-uesoftmodem'
    assert (proc/'exe').resolve().name == exe, 'Unexpected executable'
    assert (proc/'cwd').resolve() == work.resolve(), 'PID is not in the owned session'
    record.update(session=a.session, pid=pid)
    threads = []
    for task in sorted((proc/'task').iterdir(), key=lambda x: int(x.name)):
        try:
            tid = int(task.name)
            affinity = sorted(os.sched_getaffinity(tid))
            physical = sorted({int((Path('/sys/devices/system/cpu')/f'cpu{cpu}/topology/core_id').read_text()) for cpu in affinity})
            threads.append({'tid': tid, 'name': (task/'comm').read_text().strip(), 'cpus': affinity,
                            'physical_core_ids': physical, 'policy': os.sched_getscheduler(tid),
                            'priority': os.sched_getparam(tid).sched_priority})
        except (FileNotFoundError, ProcessLookupError):
            continue
    record['threads'] = threads
    count = Counter(t['name'] for t in threads)
    record['thread_name_counts'] = dict(count)
    if a.pcore_workers:
        cores = [0, 6, 8, 10] if a.role == 'ue' else [2, 6, 14]
        for index, core in enumerate(cores):
            name = f'Tpool{index}_{core}'
            check(any(t['name'] == name and t['cpus'] == [core] for t in threads), f'Missing pinned coding worker {name}')
        expected_tpool = 4 if a.role == 'ue' else 5  # gNB has a separate two-worker RU FFT pool.
        check(sum(v for k, v in count.items() if k.startswith('Tpool')) == expected_tpool,
              f'Expected exactly {expected_tpool} Tpool threads')
        if a.role == 'ue':
            for prefix_name, expected in [('DL_', 4), ('UL_', 2), ('SYNC_', 1)]:
                check(sum(v for k, v in count.items() if k.startswith(prefix_name)) == expected,
                      f'Expected {expected} actors with prefix {prefix_name}')
            check(any(t['name'] == 'UEthread_0' and t['cpus'] == [3] for t in threads), 'UE RX thread is not pinned to CPU3')
    libraries = sorted({line.split()[-1] for line in (proc/'maps').read_text().splitlines()
                        if '/' in line and Path(line.split()[-1]).name.startswith('librte_')})
    record['mapped_dpdk_libraries'] = libraries
    if a.haswell:
        for name in ['librte_eal.so', 'librte_ethdev.so',
                     'librte_net_mlx5.so' if a.role == 'gnb' else 'librte_net_ixgbe.so']:
            check(any(Path(f).name.startswith(name) for f in libraries), f'Required library is not mapped: {name}')
        for filename in libraries:
            check(in_prefix(filename), f'Mixed/old DPDK library mapped: {filename}')
        env = dict(x.split(b'=', 1) for x in (proc/'environ').read_bytes().split(b'\0') if b'=' in x)
        ealargs = env.get(b'DPDKRF_EAL_ARGS', b'').decode()
        record['eal_args'] = ealargs
        check('--force-max-simd-bitwidth=256' in ealargs.split(), 'SIMD width256 argument is missing')
print(json.dumps(record, indent=2))
raise SystemExit(1 if errors else 0)
