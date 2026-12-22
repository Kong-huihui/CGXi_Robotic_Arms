"""Read-only gate for one registered reference-gNB/current-I/O comparison.

No RF, scheduling, socket mutation or file writes. The immutable registry is
checked independently of the session manifest. Invoke only after the four gNB
thread profiles have succeeded; own UE state/e6 remain the existing UE gate.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import time

ROOT = Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
REGISTRY_SHA256 = 'a12fb69da49fc9f8b612a316f601b864fa0a6bd18577fe7ac68b20839b74aa70'
EXE = 'reference-gnb/build-reference/nr-softmodem'
LOADER = 'reference-current-io/gnb-current-v1/loader'
LOWER = 'driver-source/OAI_IF/libdpdkrf.so'
PROFILES = {'rlc6': ('RLC queue', [6], 0, 0),
            'pdcp6': ('PDCP data ind', [6], 0, 0),
            'timer6': ('pdcp_timer', [6], 0, 0),
            'gtp2': ('GTPrx_', [2], 2, 50)}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    before = path.stat()
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1048576), b''):
            h.update(chunk)
    after = path.stat()
    require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns), 'File changed while hashing')
    return h.hexdigest()


def parse_stat(text):
    parts = text.rsplit(')', 1)[1].split()
    return {'ppid': int(parts[1]), 'start_ticks': int(parts[19])}


def stat(proc):
    return parse_stat((proc / 'stat').read_text())


def argv(proc):
    return [part.decode() for part in (proc / 'cmdline').read_bytes().split(b'\0') if part]


def read_registry():
    path = Path(__file__).with_name('reference_gnb_registry.json')
    require(digest(path) == REGISTRY_SHA256, 'Reference registration changed')
    registry = json.loads(path.read_text())
    require(registry['root'] == str(ROOT), 'Wrong registered root')
    return registry


def validate_manifest(manifest, root, case, registry):
    work = root / 'private' / case
    expected = ['taskset', '-c', '8-15', str(root / EXE), '-O', str(work / 'run.conf'),
                '--thread-pool', '14,15', '--loader.oai_device.shlibpath', str(root / LOADER)]
    require(manifest.get('role') == 'gnb' and manifest.get('command') == expected,
            'Reference gNB argv differs from bounded burst-TX profile')
    options = manifest.get('experiment_options', {})
    require(options.get('reference_current_io') is True and options.get('dl_max_mcs') is None,
            'Missing current-I/O selection or unsupported MCS cap')
    for key in ('gnb_tpool_split', 'ue_pipeline_variant', 'mlx5_no_cqe_comp', 'mlx5_safe'):
        require(not options.get(key), 'Unsupported reference experiment option: ' + key)
    provenance = manifest.get('reference_source_manifest', {})
    require(provenance.get('source_head') == registry['source_head'] and
            provenance.get('source_patch_sha256') == registry['source_patch_sha256'],
            'Reference source provenance differs')
    for rel in (EXE, LOADER + '/liboai_dpdkrfdevif.so', LOWER):
        require(manifest.get('files', {}).get(str(root / rel)) == registry['files'][rel],
                'Session binary hash differs: ' + rel)
    return expected[3:]


def validate_environment(env, root):
    expected = {
        'LD_LIBRARY_PATH': ':'.join(str(root / part) for part in
            ('reference-gnb/build-reference', 'deps-haswell/lib', 'driver-source/OAI_IF', 'deps/lib')),
        'DPDKRF_REFERENCE_SINGLE_QOS': '1', 'DPDKRF_GNB_SISO_COPY_MODE': 'both',
        'DPDKRF_RX_BURST_LIMIT': '64', 'DPDKRF_RX_CORE': '4', 'DPDKRF_PACKET_LEAD': '64',
        'DPDKRF_CTRL_CORE': '6',
        'DPDKRF_EAL_ARGS': '-l 2,4,6 --main-lcore 2 -a 0000:05:00.0 --file-prefix own-gnb --socket-mem 2048 --force-max-simd-bitwidth=256',
    }
    for key, value in expected.items():
        require(env.get(key) == value, 'Unexpected environment: ' + key)
    for key in ('LD_PRELOAD', 'OAI_HARQ_LINK_DIAG', 'OAI_MAC_RATE_DIAG', 'DPDKRF_GNB_REUSE_RX_MBUF', 'DPDKRF_GNB_TX_ZERO_CACHE'):
        require(env.get(key, '') in ('', '0'), 'Unsupported active override: ' + key)


def validate_map_records(records, registry):
    required = set(registry['required_maps'])
    require(required <= set(records), 'Required reference/adapter/transport mapping absent')
    for path, row in records.items():
        name = Path(path.removesuffix(' (deleted)')).name
        critical = name.startswith(('librte_', 'libldpc', 'libdfts', 'liboai_', 'libparams_libconfig')) or name in ('libdpdkrf.so', 'nr-softmodem')
        if critical:
            require(not path.endswith(' (deleted)'), 'Deleted mapped radio artifact')
            require(path in registry['absolute_files'], 'Unregistered radio/DPDK mapping: ' + path)
            require(row['sha256'] == registry['absolute_files'][path], 'Mapped file hash changed: ' + path)
            require(row['mapping_matches_disk'], 'Mapped inode differs from hashed disk file: ' + path)


def verify_live(root, work, manifest=None):
    require(os.geteuid() == 0 and root == ROOT, 'Use owned root read-only maintenance path')
    require(re.fullmatch('[A-Za-z0-9_-]+', work.name) is not None and work == root / 'private' / work.name,
            'Invalid session directory')
    require(work.resolve() == work, 'Symlinked case directory')
    registry = read_registry()
    require(digest(root / 'patches/reference-gnb-source.patch') == registry['source_patch_sha256'],
            'Registered reference source patch changed')
    disk_manifest = json.loads((work / 'manifest.json').read_text())
    require(manifest is None or manifest == disk_manifest, 'Session manifest changed')
    manifest = disk_manifest
    expected_argv = validate_manifest(manifest, root, work.name, registry)
    pid = int((work / 'radio.pid').read_text()); supervisor = int((work / 'supervisor.pid').read_text())
    require(pid > 1 and supervisor > 1 and pid != supervisor, 'Invalid process IDs')
    proc = Path('/proc') / str(pid); parent = Path('/proc') / str(supervisor)
    before = stat(proc); parent_before = stat(parent)
    require(before['ppid'] == supervisor and parent_before['start_ticks'] <= before['start_ticks'], 'Wrong supervisor generation')
    require((proc / 'exe').resolve() == root / EXE and (proc / 'cwd').resolve() == work, 'Wrong executable or cwd')
    require(argv(proc) == expected_argv, 'Actual radio argv differs')
    parent_argv = argv(parent); script = str(root / 'scripts/radio_session.py')
    require(script in parent_argv and (parent / 'exe').resolve().name.startswith('python'), 'Wrong supervisor executable')
    index = parent_argv.index(script)
    require(parent_argv[index + 1:index + 3] == ['gnb', work.name], 'Wrong supervisor role/case')
    require('--gnb-reference' in parent_argv and '--reference-current-io' in parent_argv, 'Supervisor omitted reference selection')
    for flag in ('--harq-link-diag', '--dl-max-mcs', '--gnb-reuse-rx-mbuf', '--gnb-tx-zero-cache', '--pcore-workers', '--gnb-tpool-split', '--pdcp-reordering-ms'):
        require(flag not in parent_argv, 'Unsupported reference supervisor flag: ' + flag)
    require(os.readlink(proc / 'ns/net') == os.readlink('/proc/1/ns/net'), 'Expected gNB host network namespace')
    env = dict(part.decode().split('=', 1) for part in (proc / 'environ').read_bytes().split(b'\0') if part)
    validate_environment(env, root)
    for key, value in manifest['env'].items():
        require(env.get(key) == value, 'Actual environment differs from manifest: ' + key)
    config = work / 'run.conf'
    require(digest(config) == manifest['files'][str(config)], 'Configuration changed since launch')
    # Comment-stripped checks supplement the exact hash/argv checks; no config writes.
    text = re.sub(r'/\*.*?\*/|//[^\n]*|#[^\n]*', '', config.read_text(), flags=re.S)
    require(not re.search(r'\bdl_max_mcs\s*=', text), 'Reference MCS ceiling is unsupported')
    require(re.search(r'\bforce_256qam_off\s*=\s*1\s*;', text) is not None, 'Expected DL64QAM table')
    for name, value in (('min_rxtxtime', 6), ('dl_min_mcs', 0)):
        require(re.search(r'\b' + name + r'\s*=\s*' + str(value) + r'\s*;', text) is not None, 'Unexpected ' + name)
    # All registered radio files are immutable even when a fallback library is not mapped.
    for rel, expected_hash in registry['files'].items():
        path = root / rel
        require(path.resolve() == path and path.is_file(), 'Radio path moved/symlinked: ' + rel)
        require(digest(path) == expected_hash, 'Registered radio artifact changed: ' + rel)
    map_text = (proc / 'maps').read_text(); mapped = {}
    for line in map_text.splitlines():
        fields = line.split(None, 5)
        if len(fields) != 6 or not fields[5].startswith('/'):
            continue
        path = fields[5]
        if path in mapped:
            continue
        name = Path(path.removesuffix(' (deleted)')).name
        if name.startswith(('librte_', 'libldpc', 'libdfts', 'liboai_', 'libparams_libconfig')) or name in ('libdpdkrf.so', 'nr-softmodem'):
            require(not path.endswith(' (deleted)'), 'Deleted mapped radio artifact')
            file = Path(path); st = file.stat()
            device = tuple(int(x, 16) for x in fields[3].split(':'))
            mapped[path] = {'sha256': digest(file), 'mapping_matches_disk':
                            st.st_ino == int(fields[4]) and (os.major(st.st_dev), os.minor(st.st_dev)) == device}
    validate_map_records(mapped, registry)
    threads = []
    for profile, (name, affinity, policy, priority) in PROFILES.items():
        saved = json.loads((work / ('thread-tuning-' + profile + '.json')).read_text())
        require(saved['pid'] == pid and saved['process_start'] == before['start_ticks'] and
                saved['role'] == 'gnb' and saved['session'] == work.name and 'restored_unix' not in saved,
                'Stale or restored thread profile: ' + profile)
        require(len(saved['after']) == 1, 'Expected one tuned thread: ' + profile)
        entry = saved['after'][0]; task = proc / 'task' / str(entry['tid'])
        comm = (task / 'comm').read_text().strip()
        require(comm == entry['comm'] and (comm.startswith(name) if profile == 'gtp2' else comm == name), 'Wrong profile thread')
        require(stat(task)['start_ticks'] == entry['start_ticks'], 'Reused tuned TID')
        require(sorted(os.sched_getaffinity(entry['tid'])) == affinity and os.sched_getscheduler(entry['tid']) == policy and
                os.sched_getparam(entry['tid']).sched_priority == priority, 'Actual tuning differs: ' + profile)
        threads.append({'profile': profile, 'tid': entry['tid'], 'comm': comm, 'affinity': affinity, 'scheduler': policy, 'priority': priority})
    require(stat(proc) == before and stat(parent) == parent_before and argv(proc) == expected_argv, 'Process changed during verification')
    require((proc / 'exe').resolve() == root / EXE and (proc / 'cwd').resolve() == work, 'Radio binding changed')
    require(int((work / 'radio.pid').read_text()) == pid and int((work / 'supervisor.pid').read_text()) == supervisor, 'Case PID changed')
    return {'verified': True, 'role': 'gnb', 'case': work.name, 'pid': pid, 'start_ticks': before['start_ticks'],
            'supervisor_pid': supervisor, 'supervisor_start_ticks': parent_before['start_ticks'],
            'executable': str(root / EXE), 'executable_sha256': registry['files'][EXE],
            'registry_sha256': REGISTRY_SHA256, 'required_maps': registry['required_maps'],
            'mapped_dpdk_count': sum(Path(x).name.startswith('librte_') for x in mapped),
            'thread_profiles': threads, 'verified_unix': time.time(),
            'limitations': ['Reference stack includes RRC/PDCP/RLC and the single-QoS compatibility guard; it is not a PHY-only swap.',
                           'Hardware state and six UE workers are independently verified by the existing own-UE gate.']}


def main():
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('case'); a = p.parse_args()
    print(json.dumps(verify_live(ROOT, ROOT / 'private' / a.case)), flush=True)


if __name__ == '__main__':
    main()
