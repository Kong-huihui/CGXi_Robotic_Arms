"""Explicit bounded adapter observations; these are diagnostic runs, not acceptance."""
import hashlib
import json
import os
from pathlib import Path
import re

KEYS = ('DPDKRF_GNB_RX_CAPTURE', 'DPDKRF_GNB_RX_CAPTURE_DIR', 'DPDKRF_UE_TX_CAPTURE_DIR',
        'DPDKRF_UE_NIC_CAPTURE_DIR')
ROOTS = {'gnb': Path('/home/yuzhuo/fix_oran/hardware_migration_20261113'),
         'ue': Path('/home/kong/fix_oran/hardware_migration_20261113')}


def validate_cli(args, platform=False):
    assert args.driver == 'rebuilt' and args.dpdk_haswell
    assert not any(getattr(args, key, False) for key in ('iq_diagnostics', 'ue_reference',
        'gnb_reference', 'reference_current_io', 'reference_reliable_v2', 'ue_pipeline_variant'))
    if platform or args.role == 'ue':
        assert args.ue_control_reliable and args.ue_software_fo and args.ue_sync_iq_gain2
        assert args.rx_shift == 1 and args.rx_after_sync_shift is None and not args.rx_headroom
    if platform or args.role == 'gnb':
        assert args.siso_copy_mode == 'both'
    if platform:
        assert args.ue_driver in (None, 'rebuilt')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def registry(root, role):
    assert role in ROOTS and root == ROOTS[role] and root.resolve() == root
    path = root / 'configs/prach-capture-registry.json'
    assert path.is_file() and not path.is_symlink()
    raw = path.read_bytes()
    value = json.loads(raw)
    assert value['schema'] == 1 and value['role'] == role and value['root'] == str(root)
    assert value['mode'] == 'bounded-adapter-capture-v1'
    assert type(value.get('nic_capture', False)) is bool
    assert not value.get('nic_capture', False) or role == 'ue'
    adapter = root / 'ran/build-dpdkrf/liboai_dpdkrfdevif.so'
    exe = root / ('ran/build-dpdkrf/nr-softmodem' if role == 'gnb' else 'ran/build-dpdkrf/nr-uesoftmodem')
    lower = root / ('driver-source/OAI_IF/libdpdkrf.so' if role == 'gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so')
    assert set(value['files']) == {str(adapter), str(exe), str(lower)}
    for name, expected in value['files'].items():
        file = Path(name)
        assert file.resolve() == file and file.is_file() and not file.is_symlink()
        assert re.fullmatch('[0-9a-f]{64}', expected) and digest(file) == expected, name
    assert value['files'][str(adapter)] == value['candidate_adapter_sha256']
    if value.get('nic_capture', False):
        assert value['candidate_lower_sha256'] == value['files'][str(lower)]
    return value, hashlib.sha256(raw).hexdigest()


def activate(root, work, args, env):
    validate_cli(args)
    assert work.parent == root / 'private' and work.resolve() == work and not work.is_symlink()
    assert re.fullmatch('[A-Za-z0-9_-]+', work.name)
    assert all(key not in env for key in KEYS), 'Inherited capture overrides must be cleared'
    assert not env.get('LD_PRELOAD') and not env.get('LD_AUDIT'), 'Unregistered loader override'
    item, registered_sha = registry(root, args.role)
    if args.role == 'gnb':
        env['DPDKRF_GNB_RX_CAPTURE'] = '1'
        env['DPDKRF_GNB_RX_CAPTURE_DIR'] = str(work)
    else:
        output = work / 'prach-tx-capture'
        output.mkdir(mode=0o700, exist_ok=False)
        env['DPDKRF_UE_TX_CAPTURE_DIR'] = str(output)
        if item.get('nic_capture', False):
            nic_output = work / 'prach-nic-capture'
            nic_output.mkdir(mode=0o700, exist_ok=False)
            env['DPDKRF_UE_NIC_CAPTURE_DIR'] = str(nic_output)
    return {'mode': item['mode'], 'role': args.role, 'case': work.name,
            'registry_sha256': registered_sha, 'helper_sha256': digest(Path(__file__)),
            'files': item['files'], 'environment': {key: env[key] for key in KEYS if key in env},
            'runtime_verified': False, 'diagnostic_only': True, 'nic_capture': item.get('nic_capture', False),
            'scope': 'Host adapter and optional driver-submit samples; no airtime proof; gNB/UE windows may not overlap'}


def verify_runtime(root, work, manifest, pid):
    role = manifest['role']
    item, registered_sha = registry(root, role)
    binding = manifest['prach_capture']
    assert binding['case'] == work.name and binding['role'] == role
    assert binding['registry_sha256'] == registered_sha and binding['helper_sha256'] == digest(Path(__file__))
    assert binding['files'] == item['files']
    assert binding.get('nic_capture', False) == item.get('nic_capture', False)
    expected_environment = ({'DPDKRF_GNB_RX_CAPTURE': '1', 'DPDKRF_GNB_RX_CAPTURE_DIR': str(work)}
                            if role == 'gnb' else {'DPDKRF_UE_TX_CAPTURE_DIR': str(work / 'prach-tx-capture')})
    if item.get('nic_capture', False):
        expected_environment['DPDKRF_UE_NIC_CAPTURE_DIR'] = str(work / 'prach-nic-capture')
    assert binding['environment'] == expected_environment
    proc = Path('/proc') / str(pid)
    exe = root / ('ran/build-dpdkrf/nr-softmodem' if role == 'gnb' else 'ran/build-dpdkrf/nr-uesoftmodem')
    assert (proc / 'exe').resolve() == exe and (proc / 'cwd').resolve() == work
    expected = manifest['command'][3:]
    actual = [part.decode() for part in (proc / 'cmdline').read_bytes().split(b'\0') if part]
    assert actual == expected
    environment = dict(part.decode().split('=', 1) for part in (proc / 'environ').read_bytes().split(b'\0') if b'=' in part)
    assert not environment.get('LD_PRELOAD') and not environment.get('LD_AUDIT')
    assert {key: environment[key] for key in KEYS if key in environment} == binding['environment']
    for key, value in binding['environment'].items(): assert manifest['env'][key] == value
    maps = (proc / 'maps').read_text().splitlines()
    protected_names = {Path(name).name: name for name in item['files']}
    protected_names['liboai_device.so'] = str(root / 'ran/build-dpdkrf/liboai_dpdkrfdevif.so')
    for line in maps:
        row = line.split()
        if len(row) < 6: continue
        if Path(row[5]).name in protected_names:
            assert row[5] == protected_names[Path(row[5]).name] and len(row) == 6, 'Foreign or deleted protected mapping'
    for name, expected_sha in item['files'].items():
        assert manifest['files'][name] == expected_sha
        rows = [line.split() for line in maps if len(line.split()) >= 6 and line.split()[5] == name]
        assert rows and not any(' (deleted)' in ' '.join(row) for row in rows)
        info = Path(name).stat()
        for row in rows:
            major, minor = (int(x, 16) for x in row[3].split(':'))
            assert int(row[4]) == info.st_ino and os.makedev(major, minor) == info.st_dev
    return {'runtime_verified': True, 'pid': pid,
            'start_ticks': int((proc / 'stat').read_text().rsplit(')', 1)[1].split()[19])}
