"""Strict, read-only binding for a bounded PRACH digital-reference experiment.

The positive Q15 coefficient is independent of MAC's requested dBm metadata.
It is not calibrated RF power and does not implement calibrated power ramping.
"""
import hashlib
import json
from pathlib import Path
import re

ROOT = Path('/home/kong/fix_oran/hardware_migration_20261113')
MODE = 'prach-digital-reference-v1'
ENV = 'DPDKRF_PRACH_LINEAR_AMP'
AMPLITUDES = (32, 64, 128)
# Sealed from timing/prach_linear_amp/built-manifest.json, SHA 4f246cc2... .
EXPECTED_FILES = {
    'ran/build-dpdkrf/nr-uesoftmodem': '0a16dc645804ef8110d4095828bd23d43db6c1623c6f6f9a8d414aebf81da0b9',
    'ran/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c': '4d5c1f4a13292ca14bd458931bc3d42c735439554275da383e12df6ba1ee6941',
    'ran/common/utils/oai_prach_linear_amp.h': '7a308018f4945ba6908b06b00a4ffcfe7c4279f5a0dd90bd80a15a3031199a18',
    'ran/executables/nr-ue.c': '90c95772dd3fefae15018d56980d27e7175c7d0e4c4be30ebd2d6c0cc0e45461',
    'ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c': '305ae5b7691617eb77b98ae94b91090c136be849d01962daa923fec3265ff3f8',
    'ran/openair1/PHY/NR_UE_TRANSPORT/oai_sync_private_iq.h': '6cf55b3294f2ec890b5f98b93add663d35dcd90c7ccbbf90885dc06034382682',
}
FORBIDDEN_ENV = ('DPDKRF_RX_AFTER_TUNE_SHIFT', 'DPDKRF_RX_HEADROOM', 'DPDKRF_IQ_DIAGNOSTICS',
                 'DPDKRF_GNB_RX_CAPTURE', 'DPDKRF_GNB_RX_CAPTURE_DIR',
                 'DPDKRF_UE_TX_CAPTURE_DIR', 'DPDKRF_UE_NIC_CAPTURE_DIR')


def _require(value, message):
    if not value:
        raise ValueError(message)


def _amp(value):
    _require(type(value) is int and value in AMPLITUDES, 'PRACH coefficient must be 32, 64 or 128')
    return value


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_cli(args, platform=False):
    _amp(args.ue_prach_linear_amp)
    _require(platform or args.role == 'ue', 'PRACH digital coefficient applies only to UE')
    driver = (getattr(args, 'ue_driver', None) or args.driver) if platform else args.driver
    _require(driver == 'rebuilt' and args.dpdk_haswell, 'Registered rebuilt/Haswell UE required')
    _require(args.ue_software_fo and args.cont_fo_comp == 1 and args.ue_control_reliable and
             (args.ue_sync_iq_gain2 or getattr(args,'ue_sync_iq_gain4',False)), 'Reliable control, software FO1 and registered sync gain required')
    _require(args.rx_shift == 1 and args.rx_after_sync_shift is None and not args.rx_headroom,
             'Fixed business RX1 required')
    _require(not any(getattr(args, key, False) for key in (
        'ue_reference', 'gnb_reference', 'reference_current_io', 'reference_reliable_v2',
        'ue_pipeline_variant', 'iq_diagnostics', 'prach_capture')), 'Incompatible reference/capture experiment')


def registry(root):
    _require(root == ROOT and root.resolve() == root, 'Unexpected owned UE root')
    path = root / 'configs/ue-prach-linear-amp-registry.json'
    _require(path.is_file() and not path.is_symlink() and path.resolve() == path, 'Invalid registry path')
    raw = path.read_bytes()
    item = json.loads(raw)
    _require(type(item['schema']) is int and item['schema'] == 1 and item['mode'] == MODE, 'Registry schema/mode')
    expected = {str(root / name): digest for name, digest in EXPECTED_FILES.items()}
    _require(item['files'] == expected, 'Registry must match the exact six reviewed files')
    for name, digest in expected.items():
        file = Path(name)
        _require(file.is_file() and not file.is_symlink() and file.resolve() == file, 'Invalid registered path: '+name)
        _require(_sha(file) == digest, 'Registered PRACH candidate changed: '+name)
    return item, hashlib.sha256(raw).hexdigest()


def _validate_manifest(root, work, manifest):
    _require(work.parent == root / 'private' and work.resolve() == work and not work.is_symlink() and
             re.fullmatch('[A-Za-z0-9_-]+', work.name), 'Case must be a direct private child')
    _require(manifest['role'] == 'ue', 'UE manifest required')
    options = manifest['experiment_options']
    amp = _amp(options['ue_prach_linear_amp'])
    _require(options.get('ue_software_fo') is True and (bool(options.get('ue_sync_iq_gain2')) != bool(options.get('ue_sync_iq_gain4'))),
             'Required FO/sync launch options missing')
    _require(not any(options.get(key) for key in ('reference_current_io', 'ue_pipeline_variant', 'prach_capture')),
             'Conflicting launch options')
    _require(not any(manifest.get(key) for key in ('reference_reliable_v2', 'reference_source_manifest',
                                                 'radio_loader', 'ue_pipeline_variant', 'prach_capture')),
             'Reference or capture binding present')
    env = manifest['env']
    expected = {ENV: str(amp), 'DPDKRF_RX_SHIFT': '1', 'DPDKRF_UE_SYNC_IQ_GAIN': ('4' if options.get('ue_sync_iq_gain4') else '2'),
                'DPDKRF_UE_CTRL_RELIABLE': '1'}
    _require(all(env.get(k) == v for k, v in expected.items()), 'Required PRACH/RX/control environment mismatch')
    _require(not any(key in env for key in FORBIDDEN_ENV) and not env.get('LD_PRELOAD') and not env.get('LD_AUDIT'),
             'Uncontrolled capture/scaling/loader override')
    exe = root / 'ran/build-dpdkrf/nr-uesoftmodem'
    command = manifest['command']
    _require(len(command) >= 4 and command[:2] == ['taskset', '-c'] and command[3] == str(exe), 'Unexpected main command')
    _require(command.count('--cont-fo-comp') == 1 and command.index('--cont-fo-comp')+1 < len(command) and
             command[command.index('--cont-fo-comp')+1] == '1' and command.count('--ue-fo-compensation') == 1,
             'Actual command must select software FO1')
    return amp, exe, expected


def launch_binding(root, work, manifest):
    item, digest = registry(root)
    amp, exe, expected = _validate_manifest(root, work, manifest)
    _require(manifest['files'][str(exe)] == item['files'][str(exe)], 'Manifest main hash mismatch')
    return {'mode': MODE, 'case': work.name, 'q15_coefficient': amp,
            'registry_sha256': digest, 'helper_sha256': _sha(Path(__file__)),
            'main_sha256': item['files'][str(exe)], 'environment': expected,
            'scope': 'Explicit PRACH Q15 reference coefficient; requested dBm unchanged; RF power uncalibrated'}


def verify_log(text, expected_amp):
    amp = _amp(expected_amp)
    init_pattern = re.compile(r'PRACH_LINEAR_AMP_INIT enabled=(\d+) q15_coefficient=(\d+) requested_dbm_unchanged=(\d+) calibrated_rf_dbm=(\d+)')
    call_pattern = re.compile(r'PRACH_LINEAR_AMP_CALL record=(\d+) frame=(-?\d+) slot=(\d+) preamble=(\d+) requested_dbm=(-?\d+) q15_coefficient=(\d+)')
    marker = re.compile(r'(?<![A-Za-z0-9_])PRACH_LINEAR_AMP(?:_[A-Za-z0-9_]+)?')
    clean = re.sub(r'\x1b\[[0-9;]*m', '', text)
    initializations, calls, errors = [], [], []
    for line in clean.splitlines():
        found = marker.search(line)
        if not found:
            continue
        record = line[found.start():].strip()
        init = init_pattern.fullmatch(record)
        call = call_pattern.fullmatch(record)
        if init:
            initializations.append(dict(zip(('enabled', 'q15_coefficient', 'requested_dbm_unchanged',
                                            'calibrated_rf_dbm'), map(int, init.groups()))))
        elif call:
            calls.append(dict(zip(('record', 'frame', 'slot', 'preamble', 'requested_dbm', 'q15_coefficient'),
                                  map(int, call.groups()))))
        else:
            errors.append('Malformed or incomplete PRACH amplitude record')
    if len(initializations) != 1:
        errors.append('Exactly one PRACH amplitude initialization required')
    if any(row != {'enabled': 1, 'q15_coefficient': amp, 'requested_dbm_unchanged': 1,
                   'calibrated_rf_dbm': 0} for row in initializations):
        errors.append('PRACH initialization mode or coefficient mismatch')
    if not 1 <= len(calls) <= 16:
        errors.append('At least one and at most sixteen real generator calls required')
    if sorted(row['record'] for row in calls) != list(range(1, len(calls)+1)):
        errors.append('Duplicate, missing or stale PRACH call sequence')
    if any(row['q15_coefficient'] != amp or not 0 <= row['frame'] <= 1023 or
           not 0 <= row['slot'] < 20 or not 0 <= row['preamble'] < 64 or
           not -32768 <= row['requested_dbm'] <= 32767 for row in calls):
        errors.append('PRACH call coefficient or geometry mismatch')
    return {'state_verified': not errors, 'errors': errors, 'mode': MODE, 'q15_coefficient': amp,
            'initializations': initializations, 'calls': calls, 'actual_generator_call_observed': bool(calls),
            'requested_dbm_unchanged': True, 'calibrated_rf_dbm': False,
            'scope': 'Registered generator selection and bounded call records; not calibrated RF power, ramping, airtime or gNB reception proof'}


def verify_live(root, work, manifest, text):
    item, digest = registry(root)
    amp, exe, expected_env = _validate_manifest(root, work, manifest)
    binding = manifest['ue_prach_linear_amp']
    _require(binding['mode'] == MODE and binding['case'] == work.name and binding['q15_coefficient'] == amp and
             binding['registry_sha256'] == digest and binding['helper_sha256'] == _sha(Path(__file__)), 'Stale launch binding')
    _require(binding['main_sha256'] == item['files'][str(exe)] == manifest['files'][str(exe)] and
             binding['environment'] == expected_env, 'Main/environment launch binding mismatch')
    pid = int((work/'radio.pid').read_text())
    _require(type(binding['pid']) is int and pid > 0 and pid == binding['pid'], 'PID binding mismatch')
    proc = Path('/proc')/str(pid)
    def start():
        return int((proc/'stat').read_text().rsplit(')', 1)[1].split()[19])
    _require(type(binding['start_ticks']) is int and start() == binding['start_ticks'], 'Process start time mismatch')
    _require((proc/'exe').resolve() == exe and (proc/'cwd').resolve() == work, 'Actual main/cwd mismatch')
    actual = dict(part.split(b'=', 1) for part in (proc/'environ').read_bytes().split(b'\0') if b'=' in part)
    _require(all(actual.get(k.encode()) == v.encode() for k, v in expected_env.items()), 'Actual PRACH/RX/control environment mismatch')
    _require(not any(k.encode() in actual for k in FORBIDDEN_ENV) and not actual.get(b'LD_PRELOAD') and
             not actual.get(b'LD_AUDIT'), 'Actual forbidden environment override')
    _require((proc/'cmdline').read_bytes().rstrip(b'\0').split(b'\0') ==
             [x.encode() for x in manifest['command'][3:]], 'Actual argv mismatch')
    log = work/'radio.log'
    info = log.stat()
    _require(not log.is_symlink() and log.resolve() == log and
             [info.st_dev, info.st_ino] == binding['log_identity'], 'Actual log identity mismatch')
    for number in ('1', '2'):
        attached = (proc/'fd'/number).stat()
        _require((attached.st_dev, attached.st_ino) == (info.st_dev, info.st_ino), 'Actual stdout/stderr log mismatch')
    # Caller may have read a prefix just before the running process appended more.
    # An arbitrary old log or a selected marker excerpt cannot substitute for it.
    live_text = log.read_text(errors='replace')
    _require(live_text.startswith(text), 'Supplied log is not a prefix of the bound current log')
    result = verify_log(text, amp)
    _require(start() == binding['start_ticks'] and (proc/'exe').resolve() == exe and
             (log.stat().st_dev, log.stat().st_ino) == (info.st_dev, info.st_ino), 'Process/log changed during verification')
    result['identity'] = {'pid': pid, 'start_ticks': binding['start_ticks'], 'main_sha256': binding['main_sha256']}
    return result
