"""Verify the owned gNB's actual runtime RX-burst setting; never start/stop RF.

64 is the unchanged default and has no CONFIG line when diagnostics are OFF.
8/16/32 must have exactly one cold-path CONFIG record from the sealed driver.
The record proves the maximum requested RX batch, not actual batch occupancy,
NIC completion, FPGA arrival, or a throughput improvement.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import time

ROOT = Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
MODE = 'gnb-runtime-rx-burst-v1'
LIMITS = (8, 16, 32, 64)
MAX_LOG_BYTES = 64 * 1024 * 1024
MAX_FINAL_LOG_BYTES = 512 * 1024 * 1024
FILES = {
    'ran/build-dpdkrf/nr-softmodem': 'c797f8bf48e1a108627fc765f1d39b7e58df73d1cac9074d77a1a521598efb43',
    'ran/build-dpdkrf/liboai_dpdkrfdevif.so': '947fdd6efcdbb321702601b409ab73ae7071a95f1eca4d0c0747b074e036a633',
    'driver-source/OAI_IF/libdpdkrf.so': '997d6be5b3f6f84a9e776cdc97520996ba032d2471be9ff05aec643184c31bd8',
}


def files_for(manifest):
    files = dict(FILES)
    shift = manifest['env'].get('DPDKRF_GNB_RX_SHIFT')
    if shift is not None:
        require(shift in ('0','1','2','3','4'), 'Unregistered receive digital scaling')
        files['ran/build-dpdkrf/liboai_dpdkrfdevif.so'] = '2f48671646ebc11118857f57bac33eb0193240b1405307e0f47ae0476e14b32c'
    return files


def verify_scale_log(text, shift, final=False):
    if shift is None:
        return {'verified': 'OWN_GNB_RX_SCALE_' not in text, 'enabled':False}
    init = re.findall(r'OWN_GNB_RX_SCALE_INIT shift=(\d+) multiplier=(\d+) tx_unchanged=1',text)
    end = re.findall(r'OWN_GNB_RX_SCALE_FINAL shift=(\d+) calls=(\d+) components=(\d+) clipped=(\d+)',text)
    good = init == [(shift,str(1<<int(shift)))]
    if final:
        good = good and len(end)==1 and end[0][0]==shift and int(end[0][1])>0 and int(end[0][2])>0 and int(end[0][3])==0
    return {'verified':bool(good),'shift':int(shift),'initialization':init,'final':end,'clipping_free_final_required':True,'scope':'Receiver numeric adaptation only; not RF gain or EVM'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def selected_environment(environment):
    return {k: v for k, v in environment.items()
            if k.startswith(('DPDKRF', 'OAI_HARQ_', 'OAI_RLC_', 'OAI_MAC_')) or k == 'LD_LIBRARY_PATH'}


def validate_manifest(root, work, manifest, limit):
    require(type(limit) is int and limit in LIMITS, 'Unsupported RX-burst limit')
    require(root.is_absolute() and root.resolve() == root and work.parent == root / 'private' and
            work.resolve() == work and re.fullmatch('[A-Za-z0-9_-]+', work.name), 'Unsafe root/case path')
    require(manifest['role'] == 'gnb', 'Not a gNB manifest')
    env = manifest['env']
    require(env.get('DPDKRF_RX_BURST_LIMIT') == str(limit), 'Manifest RX limit mismatch')
    require(env.get('DPDKRF_PACKET_LEAD') == '64', 'Single-factor comparison requires packet lead64')
    require(env.get('DPDKRF_RX_CORE') == '4' and env.get('DPDKRF_GNB_SISO_COPY_MODE') == 'both',
            'Unexpected poll core or SISO transport mode')
    require(env.get('DPDKRF_POLL_DIAG') in (None, '0'), 'Poll diagnostics must remain OFF')
    for name in ('DPDKRF_CONTROL_ONLY', 'DPDKRF_GNB_REUSE_RX_MBUF', 'DPDKRF_GNB_TX_ZERO_CACHE'):
        require(name not in env, 'Unexpected simultaneous transport experiment: ' + name)
    require(not env.get('LD_PRELOAD') and not env.get('LD_AUDIT'), 'Unexpected loader injection')
    exe = root / 'ran/build-dpdkrf/nr-softmodem'
    command = manifest['command']
    require(isinstance(command, list) and len(command) > 3 and
            command[0] == 'taskset' and command[1] == '-c' and command[3] == str(exe), 'Unexpected launcher/main command')
    configs = [command[i + 1] for i, v in enumerate(command[:-1]) if v == '-O']
    require(configs == [str(work / 'run.conf')], 'Command is not bound to this case configuration')
    for relative, expected in files_for(manifest).items():
        path = root / relative
        require(manifest['files'].get(str(path)) == expected, 'Manifest binary is not the sealed burst-capable build')
        require(path.resolve() == path and path.is_file() and not path.is_symlink() and sha(path) == expected,
                'Actual sealed binary changed: ' + relative)
    return selected_environment(env)


def launch_binding(root, work, manifest, limit):
    environment = validate_manifest(root, work, manifest, limit)
    return {'mode': MODE, 'case': work.name, 'limit': limit, 'packet_lead': 64,
            'helper_sha256': sha(Path(__file__)), 'environment': environment,
            'files': {str(root / rel): value for rel, value in files_for(manifest).items()},
            'scope': 'Runtime maximum RX batch; no RF arrival or performance proof'}


def process_binding(pid, output):
    require(type(pid) is int and pid > 0, 'Invalid radio PID')
    proc = Path('/proc') / str(pid)
    start = int((proc / 'stat').read_text().rsplit(')', 1)[1].split()[19])
    info = os.fstat(output.fileno())
    return {'pid': pid, 'start_ticks': start, 'log_identity': [info.st_dev, info.st_ino]}


def verify_log(text, expected_limit, allow_absent=False):
    require(type(expected_limit) is int and expected_limit in LIMITS, 'Unsupported RX-burst limit')
    clean = re.sub(r'\x1b\[[0-9;]*m', '', text)
    records, errors = [], []
    for line in clean.splitlines(keepends=True):
        marker = re.search(r'(?<![A-Za-z0-9_])DPDKRF_POLL_CONFIG', line)
        if marker:
            if not line.endswith('\n'):
                errors.append('Incomplete final RX-burst initialization line')
                continue
            item = re.fullmatch(r'DPDKRF_POLL_CONFIG enabled=([01]) rx_burst_limit=(\d+)', line[marker.start():].strip())
            if item:
                records.append({'enabled': int(item[1]), 'rx_burst_limit': int(item[2])})
            else:
                errors.append('Malformed RX-burst initialization record')
    expected = [] if expected_limit == 64 else [{'enabled': 0, 'rx_burst_limit': expected_limit}]
    if records != expected:
        errors.append('Missing, duplicate or conflicting RX-burst initialization')
    if re.search(r'(?<![A-Za-z0-9_])DPDKRF_POLL_DIAG\s', clean):
        errors.append('Unexpected hot-path poll diagnostics')
    if 'Invalid DPDKRF_RX_BURST_LIMIT' in clean:
        errors.append('Driver rejected RX-burst setting')
    pending = (allow_absent and expected_limit != 64 and not records and
               errors == ['Missing, duplicate or conflicting RX-burst initialization'] and
               'DPDKRF_POLL_CONFIG' not in clean and
               not any(clean.rstrip().endswith('DPDKRF_POLL_CONFIG'[:n]) for n in range(7, len('DPDKRF_POLL_CONFIG'))))
    return {'verified': not errors, 'errors': errors, 'limit': expected_limit,
            'status': 'pending_final_init' if pending else 'verified' if not errors else 'failed',
            'final_verification_required': pending,
            'configuration_line_observed': bool(records), 'configuration_records': records,
            'default64_evidence': 'Sealed executable plus actual environment; driver emits no default CONFIG line' if expected_limit == 64 else None,
            'scope': 'Selected upper bound for rte_eth_rx_burst; not measured batch sizes or FPGA on-time delivery'}


def verify_mappings(text, root, manifest=None):
    """Reject stale/foreign mappings even if files on disk now have good hashes."""
    for relative in (files_for(manifest) if manifest is not None else FILES):
        path = root / relative
        rows = [line.split() for line in text.splitlines() if path.name in line]
        info = path.stat()
        require(rows and all(len(row) == 6 and row[5] == str(path) and int(row[4]) == info.st_ino and
                             tuple(int(x, 16) for x in row[3].split(':')) == (os.major(info.st_dev), os.minor(info.st_dev))
                             for row in rows), 'Unexpected, replaced or deleted mapping: ' + path.name)


def verify_live(root, work, manifest, expected_limit):
    expected = validate_manifest(root, work, manifest, expected_limit)
    bound = manifest['gnb_rx_burst']
    require(bound['mode'] == MODE and bound['case'] == work.name and bound['limit'] == expected_limit and
            bound['packet_lead'] == 64 and bound['helper_sha256'] == sha(Path(__file__)) and
            bound['environment'] == expected and bound['files'] == {str(root / rel): value for rel, value in files_for(manifest).items()},
            'Stale or mismatched RX-burst launch binding')
    pid = int((work / 'radio.pid').read_text())
    require(type(bound['pid']) is int and pid == bound['pid'] and pid > 0, 'PID mismatch')
    proc = Path('/proc') / str(pid)
    exe = root / 'ran/build-dpdkrf/nr-softmodem'

    def start():
        return int((proc / 'stat').read_text().rsplit(')', 1)[1].split()[19])

    require(type(bound['start_ticks']) is int and start() == bound['start_ticks'], 'Radio process identity changed')
    require((proc / 'exe').resolve() == exe and (proc / 'cwd').resolve() == work, 'Wrong executable or working directory')
    require((proc / 'cmdline').read_bytes().rstrip(b'\0').split(b'\0') ==
            [x.encode() for x in manifest['command'][3:]], 'Actual argv mismatch')
    environment = dict(x.split('=', 1) for x in (proc / 'environ').read_bytes().decode().split('\0') if '=' in x)
    require(selected_environment(environment) == expected and not environment.get('LD_PRELOAD') and
            not environment.get('LD_AUDIT'), 'Actual runtime environment mismatch')
    verify_mappings((proc / 'maps').read_text(), root, manifest)
    log = work / 'radio.log'
    require(log.resolve() == log and not log.is_symlink(), 'Unsafe log path')
    with log.open('rb') as stream:
        info = os.fstat(stream.fileno())
        require([info.st_dev, info.st_ino] == bound['log_identity'], 'Launch log identity mismatch')
        for number in ('1', '2'):
            attached = (proc / 'fd' / number).stat()
            require((attached.st_dev, attached.st_ino) == (info.st_dev, info.st_ino), 'Actual stdout/stderr mismatch')
        require(info.st_size <= MAX_LOG_BYTES, 'Unexpectedly large pre-attach log')
        captured = stream.read(info.st_size)
        require(len(captured) == info.st_size, 'Log truncated during verification')
        result = verify_log(captured.decode(errors='replace'), expected_limit, allow_absent=True)
        scale = verify_scale_log(captured.decode(errors='replace'), manifest['env'].get('DPDKRF_GNB_RX_SHIFT'))
        require(scale['verified'], 'Receive scale initialization mismatch')
        result['rx_digital_scale'] = scale
    require(start() == bound['start_ticks'] and (proc / 'exe').resolve() == exe and
            (log.stat().st_dev, log.stat().st_ino) == (info.st_dev, info.st_ino), 'Identity changed during verification')
    result.update(case=work.name, pid=pid, start_ticks=bound['start_ticks'], driver_sha256=FILES['driver-source/OAI_IF/libdpdkrf.so'],
                  captured_log_bytes=info.st_size, captured_log_sha256=hashlib.sha256(captured).hexdigest(),
                  log_identity=bound['log_identity'], launch_binding=bound,
                  manifest_sha256=sha(work/'manifest.json'), helper_sha256=sha(Path(__file__)),
                  live_binding_verified=True, actual_environment_verified=True, runtime_driver_mapping_verified=True)
    return result


def verify_after_stop(root, work, manifest, limit, live):
    validate_manifest(root, work, manifest, limit)
    bound = manifest['gnb_rx_burst']
    require(live.get('live_binding_verified') is True and live.get('actual_environment_verified') is True and
            live.get('runtime_driver_mapping_verified') is True and
            (live.get('verified') is True or live.get('status') == 'pending_final_init'), 'Missing valid live proof')
    require(live.get('case') == work.name and live.get('limit') == limit and live.get('launch_binding') == bound and
            live.get('pid') == bound['pid'] and live.get('start_ticks') == bound['start_ticks'] and
            live.get('helper_sha256') == sha(Path(__file__)) and live.get('manifest_sha256') == sha(work/'manifest.json'),
            'Live receipt or manifest binding changed')
    proc = Path('/proc') / str(bound['pid'])
    if proc.exists():
        require(int((proc/'stat').read_text().rsplit(')',1)[1].split()[19]) != bound['start_ticks'],
                'Same-generation radio is still alive')
    log = work/'radio.log'
    require(log.resolve() == log and not log.is_symlink(), 'Unsafe final log')
    with log.open('rb') as stream:
        info = os.fstat(stream.fileno())
        require([info.st_dev, info.st_ino] == bound['log_identity'] == live.get('log_identity'), 'Final log inode changed')
        size = live.get('captured_log_bytes')
        require(type(size) is int and 0 <= size <= MAX_LOG_BYTES and size <= info.st_size <= MAX_FINAL_LOG_BYTES,
                'Final log truncated or excessive')
        data = stream.read(info.st_size)
        require(len(data) == info.st_size and hashlib.sha256(data[:size]).hexdigest() == live.get('captured_log_sha256'),
                'Captured live log prefix changed')
        result = verify_log(data.decode(errors='replace'), limit)
        scale = verify_scale_log(data.decode(errors='replace'), manifest['env'].get('DPDKRF_GNB_RX_SHIFT'), final=True)
        require(scale['verified'], 'Receive scale final mismatch or clipping')
        result['rx_digital_scale'] = scale
        after = log.stat()
        require((after.st_dev,after.st_ino,after.st_size) == (info.st_dev,info.st_ino,info.st_size), 'Final log changed during verification')
    require(not proc.exists() or int((proc/'stat').read_text().rsplit(')',1)[1].split()[19]) != bound['start_ticks'],
            'Same-generation radio appeared during final check')
    result.update(case=work.name, pid=bound['pid'], start_ticks=bound['start_ticks'], phase='after_stop',
                  live_binding_verified=True, log_prefix_verified=True, same_generation_stopped=True,
                  log_identity=bound['log_identity'], final_log_sha256=hashlib.sha256(data).hexdigest(),
                  helper_sha256=sha(Path(__file__)), files=bound['files'])
    return result


def read_live_manifest(work, timeout=10):
    """Wait for radio_session's one-time12s mapped_libraries commit, not a fixed delay."""
    deadline = time.monotonic() + timeout
    path = work/'manifest.json'
    while True:
        try:
            raw = path.read_bytes()
            manifest = json.loads(raw)
            if isinstance(manifest.get('mapped_libraries'), dict) and manifest['mapped_libraries']:
                digest = hashlib.sha256(raw).hexdigest()
                require(sha(path) == digest, 'Manifest changed while loading runtime mappings')
                return manifest, digest
        except (FileNotFoundError, json.JSONDecodeError):
            pass  # The supervisor writes the JSON once more after observing maps.
        require(time.monotonic() < deadline, 'Timed out waiting for recorded runtime mappings')
        time.sleep(min(.1, max(0, deadline-time.monotonic())))


def inspect(case, limit, after_stop=False):
    require(Path(__file__).resolve().parents[1] == ROOT and re.fullmatch('[A-Za-z0-9_-]+', case), 'Unexpected helper location/case')
    work = ROOT / 'private' / case
    if after_stop:
        manifest = json.loads((work / 'manifest.json').read_text())
        live = json.loads((work/'rx-burst-verification.json').read_text())
        result = verify_after_stop(ROOT,work,manifest,limit,live)
    else:
        manifest, manifest_digest = read_live_manifest(work)
        result = verify_live(ROOT, work, manifest, limit)
        require(result['manifest_sha256'] == manifest_digest and sha(work/'manifest.json') == manifest_digest,
                'Manifest changed during live verification')
    (work / ('rx-burst-final-verification.json' if after_stop else 'rx-burst-verification.json')).write_text(json.dumps(result, indent=2) + '\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case')
    parser.add_argument('--limit', type=int, choices=LIMITS, required=True)
    parser.add_argument('--after-stop', action='store_true')
    args = parser.parse_args()
    result = inspect(args.case, args.limit, args.after_stop)
    print(json.dumps(result))
    raise SystemExit(0 if result['verified'] or (not args.after_stop and result.get('status') == 'pending_final_init' and result.get('live_binding_verified') is True) else 2)
