"""Explicit owned-main continuous software FO experiment, with read-only launch proof.

Hardware acknowledgements prove nominal RF targets only. They do not prove that
the software estimator/rotator executed, or that its estimates were correct.
"""
import hashlib
import json
import os
import re
import stat
from pathlib import Path
from rf_channel_plan import NOMINAL,LEGACY_NOMINAL,verify_binding

ROOT = Path('/home/kong/fix_oran/hardware_migration_20261113')
FORBIDDEN_ENV = ('DPDKRF_RX_AFTER_TUNE_SHIFT', 'DPDKRF_RX_HEADROOM')


def validate_cli(args, platform=False):
    assert args.ue_software_fo
    assert platform or args.role == 'ue', 'Software FO applies only to owned UE'
    assert args.ue_control_reliable and args.dpdk_haswell
    driver = (args.ue_driver or args.driver) if platform else args.driver
    assert driver == 'rebuilt', 'Software FO requires the verified rebuilt UE driver'
    assert args.cont_fo_comp == 1, 'Explicit software FO requires --cont-fo-comp 1'
    assert args.rx_shift == 1 and not args.rx_headroom and args.rx_after_sync_shift is None, 'Software FO requires fixed RX shift1, without after-tune/headroom hooks'
    assert args.rxgain in (18, 30) and getattr(args, 'txgain', 0) == 0, 'Unsupported software FO receive setting or TX attenuation'
    assert not args.ue_reference and not args.gnb_reference and not args.reference_current_io
    assert not getattr(args, 'reference_reliable_v2', False) and not args.ue_pipeline_variant


def one_option(command, name):
    assert command.count(name) == 1, 'Missing/duplicate option ' + name
    index = command.index(name)
    assert index + 1 < len(command)
    return command[index + 1]


def validate_manifest(root, work, manifest):
    assert root == ROOT and root.resolve() == root
    assert work.parent == root / 'private' and re.fullmatch('[A-Za-z0-9_-]+', work.name)
    assert work.resolve() == work and not work.is_symlink()
    assert manifest['role'] == 'ue' and manifest['experiment_options'].get('ue_software_fo') is True
    nominal_hz=verify_binding(manifest['rf_channel_plan'])
    assert not manifest.get('ue_pipeline_variant') and not manifest.get('reference_reliable_v2')
    assert not manifest.get('reference_source_manifest') and not manifest.get('radio_loader')
    command = manifest['command']
    executable = root / 'ran/build-dpdkrf/nr-uesoftmodem'
    assert command[:2] == ['taskset', '-c'] and command[3] == str(executable)
    assert one_option(command, '--ue-rxgain') in ('18', '30')
    for key, value in {'--cont-fo-comp': '1', '-C': str(nominal_hz), '-r':str(manifest['rf_channel_plan']['prbs']),
                       '--ssb':str(manifest['rf_channel_plan']['ssb_start_subcarrier']), '--ue-txgain': '0',
                       '--loader.oai_device.shlibpath': str(executable.parent)}.items():
        assert one_option(command, key) == value, 'Software FO argument mismatch: ' + key
    assert command.count('--ue-fo-compensation') == 1
    assert '--ue-scan-carrier' not in command and '--agc' not in command
    env = manifest['env']
    assert env.get('DPDKRF_UE_CTRL_RELIABLE') == '1' and env.get('DPDKRF_RX_SHIFT') == '1'
    assert not any(key in env for key in FORBIDDEN_ENV), 'Uncontrolled RX scaling hook present'
    assert not executable.is_symlink() and executable.resolve() == executable
    assert hashlib.sha256(executable.read_bytes()).hexdigest() == manifest['files'][str(executable)]
    return executable


def launch_binding(root, work, manifest):
    validate_manifest(root, work, manifest)
    return {'mode': 'continuous-software-FO1-fixedRX1', 'case': work.name,
            'nominal_hz': manifest['rf_channel_plan']['nominal_hz'], 'helper_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'scope': 'Launch configuration and nominal hardware state, not proof of executed software rotation'}


def process_binding(pid, stream):
    proc = Path('/proc') / str(pid)
    info = os.fstat(stream.fileno())
    return {'pid': pid, 'start_ticks': int((proc / 'stat').read_text().rsplit(')', 1)[1].split()[19]),
            'log_identity': [info.st_dev, info.st_ino]}


def verify_nominal_log(text, base_verify, nominal_hz=LEGACY_NOMINAL, rxgain=30):
    clean = re.sub(r'\x1b\[[0-9;]*m', '', text)
    assert rxgain in (18, 30)
    result = base_verify(clean, rxgain, 0, require_frequency=False,nominal_hz=nominal_hz)
    errors = list(result['errors'])
    records = result['records']
    for row in records:
        if row.get('phase') not in ('startup', 'frequency'):
            errors.append('Unknown software FO hardware-control phase')
        for field in ('expected', 'observed'):
            values = row.get(field, {})
            if any(type(values.get(k)) is not int or values.get(k) != nominal_hz for k in ('rx_hz', 'tx_hz')):
                errors.append('Software FO requires every hardware reply to remain nominal')
    requests = [tuple(map(int, item)) for item in re.findall(r'1freq\s*=\s*(\d+)\s+(\d+)', clean)]
    startup_requests = [tuple(map(int, item)) for item in re.findall(r'set freq\s*=\s*(\d+)\s+(\d+)', clean)]
    if any(item != (nominal_hz, nominal_hz) for item in requests + startup_requests):
        errors.append('Non-nominal hardware tuning request in software FO mode')
    # A nominal reset requested by the resynchronization path is permitted only
    # when its state reply is present. There is no echoed transaction ID.
    if len(requests) != sum(row.get('phase') == 'frequency' for row in records):
        errors.append('Nominal frequency-reset request/reply count mismatch')
    shifts = [int(value) for value in re.findall(r'DPDKRF_RX_SCALE shift=(\d+)\b', clean)]
    if not shifts or any(value != 1 for value in shifts):
        errors.append('Fixed RX shift1 was not confirmed by adapter initialization')
    if 'DPDKRF_RX_AFTER_TUNE_SHIFT active=' in clean or 'DPDKRF_RX_HEADROOM raw_peak=' in clean:
        errors.append('Dynamic RX scaling executed in fixed-shift experiment')
    sync = re.findall(r'Got synch: hw_slot_offset (-?\d+), carrier off (-?\d+) Hz', clean)
    if not sync:
        errors.append('No completed initial synchronization was observed')
    result.update(state_verified=not errors, errors=sorted(set(errors)), mode='software-FO1-fixedRX1',
                  observed_rx_shifts=shifts, nominal_resets=len(requests), initial_sync_count=len(sync),
                  last_initial_cfo_hz=int(sync[-1][1]) if sync else None,
                  scope='Verified owned-main argv/env/RX-scale and nominal hardware replies. No direct proof of software estimator/rotator execution or accuracy.')
    return result


def verify_live(root, work, manifest, text, base_verify):
    executable = validate_manifest(root, work, manifest)
    binding = manifest['ue_software_fo']
    nominal_hz=verify_binding(manifest['rf_channel_plan'])
    assert binding['case'] == work.name and binding['nominal_hz'] == nominal_hz
    assert binding['mode'] == 'continuous-software-FO1-fixedRX1'
    assert hashlib.sha256(Path(__file__).read_bytes()).hexdigest() == binding['helper_sha256']
    pid = int((work / 'radio.pid').read_text())
    assert pid == binding['pid']
    proc = Path('/proc') / str(pid)
    start = lambda: int((proc / 'stat').read_text().rsplit(')', 1)[1].split()[19])
    assert start() == binding['start_ticks'] and (proc / 'exe').resolve() == executable
    assert (proc / 'cwd').resolve() == work
    actual = (proc / 'cmdline').read_bytes().rstrip(b'\0').split(b'\0')
    assert actual == [arg.encode() for arg in manifest['command'][3:]], 'Actual argv differs from software FO manifest'
    live_env = dict(item.split(b'=', 1) for item in (proc / 'environ').read_bytes().split(b'\0') if b'=' in item)
    for key in ('DPDKRF_RX_SHIFT', 'DPDKRF_UE_CTRL_RELIABLE'):
        assert live_env.get(key.encode()) == b'1', 'Actual environment differs from software FO manifest'
    assert not any(key.encode() in live_env for key in FORBIDDEN_ENV)
    log = work / 'radio.log'
    info = log.stat()
    assert stat.S_ISREG(info.st_mode) and not log.is_symlink()
    assert [info.st_dev, info.st_ino] == binding['log_identity']
    for fd in ('1', '2'):
        attached = (proc / 'fd' / fd).stat()
        assert (attached.st_dev, attached.st_ino) == (info.st_dev, info.st_ino)
    rxgain = int(one_option(manifest['command'], '--ue-rxgain'))
    result = verify_nominal_log(text, base_verify, nominal_hz=nominal_hz, rxgain=rxgain)
    assert start() == binding['start_ticks'] and (proc / 'exe').resolve() == executable
    result['software_fo_launch_verification'] = {'pid': pid, 'start_ticks': binding['start_ticks'],
        'exe_sha256': manifest['files'][str(executable)], 'actual_argv_and_environment_verified': True,
        'fixed_rx_shift': 1, 'log_identity': binding['log_identity']}
    return result
