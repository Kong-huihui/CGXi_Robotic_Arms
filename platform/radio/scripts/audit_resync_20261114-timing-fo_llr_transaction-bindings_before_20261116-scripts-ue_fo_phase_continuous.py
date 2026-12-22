"""Read-only gate for the sealed, default-OFF block phase experiment.

Uses the reviewed PRACH gate for PID/start/argv/cwd/log-FD validation.  A single
initialization proves selection of this function branch, not CFO accuracy,
cross-call phase continuity, RF calibration, or decoder correctness.
"""
import hashlib
import json
from pathlib import Path
import re
import ue_prach_linear_amp as prach

ROOT = Path('/home/kong/fix_oran/hardware_migration_20261113')
MODE = 'phase-continuous-block-fo-v1'
ENV = 'OAI_FO_PHASE_CONTINUOUS'
PRACH_HELPER_SHA256 = 'f33a2bef93362405404fcd96ffcf38b942a40659b0bde7d1db9ffd044f493f03'
EXPECTED_FILES = {
    'ran/build-dpdkrf/nr-uesoftmodem': 'f249c835981052c4b947b0bee14e8b9fdd78633381222eb30dd619102c62bf38',
    'ran/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c': '4d5c1f4a13292ca14bd458931bc3d42c735439554275da383e12df6ba1ee6941',
    'ran/common/utils/oai_prach_linear_amp.h': '7a308018f4945ba6908b06b00a4ffcfe7c4279f5a0dd90bd80a15a3031199a18',
    'ran/executables/nr-ue.c': '90c95772dd3fefae15018d56980d27e7175c7d0e4c4be30ebd2d6c0cc0e45461',
    'ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c': '40d8a6e3e2b4aa5f0893c19bfd351893d9b051f6a340b1436d020898c0c01391',
    'ran/openair1/PHY/NR_UE_TRANSPORT/oai_sync_private_iq.h': '5d6e637fc1921b603f2b379a367637eaebe6cc5aabbf2e7a1bc876161908a6f6',
    'ran/openair1/PHY/nr_phy_common/src/nr_phy_common.c': 'feee4e24bb0ac589d9b602cbc1a7822fef4240f05bd08fa13771b70fba4a1d29',
    'ran/common/utils/oai_fo_phase_continuous.h': 'e9c99b599ceb47f4f146f94cf462a6e03cdd4fced8f9ee36be282e404b5c92eb',
}
INIT = 'FO_PHASE_CONTINUOUS_INIT mode=1 chunk=128 lut_phases=512 immutable_base=1 timestamp_api_unchanged=1'
SCOPE = ('Registered within-call digital oscillator branch; no proof of CFO estimate accuracy, '
         'global cross-call continuity, RF EVM, calibrated power, or successful decoding')


def _require(value, message):
    if not value:
        raise ValueError(message)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_cli(args, platform=False):
    _require(args.ue_fo_phase_continuous is True, 'Explicit UE phase-continuous selection required')
    prach.validate_cli(args, platform)


def registry(root):
    _require(root == ROOT and root.resolve() == root, 'Unexpected owned UE root')
    path = root / 'configs/ue-fo-phase-continuous-registry.json'
    _require(path.is_file() and not path.is_symlink() and path.resolve() == path, 'Invalid FO registry path')
    raw = path.read_bytes()
    item = json.loads(raw)
    expected = {str(root / name): digest for name, digest in EXPECTED_FILES.items()}
    _require(type(item['schema']) is int and item['schema'] == 1 and item['mode'] == MODE, 'FO registry schema/mode')
    _require(item['files'] == expected, 'FO registry must contain the exact eight reviewed files')
    for name, digest in expected.items():
        file = Path(name)
        _require(file.is_file() and not file.is_symlink() and file.resolve() == file, 'Invalid FO registered path')
        _require(_sha(file) == digest, 'FO registered file changed: '+name)
    _require(_sha(Path(prach.__file__)) == PRACH_HELPER_SHA256, 'FO gate requires the sealed PRACH dependency')
    _require(prach.EXPECTED_FILES == {key: value for key, value in EXPECTED_FILES.items()
                                    if key in prach.EXPECTED_FILES} and len(prach.EXPECTED_FILES) == 6,
             'PRACH dependency registers a different candidate')
    return item, hashlib.sha256(raw).hexdigest()


def _validate_manifest(root, work, manifest):
    amp, exe, required = prach._validate_manifest(root, work, manifest)
    _require(manifest['experiment_options'].get('ue_fo_phase_continuous') is True,
             'FO experiment option missing')
    _require(manifest['env'].get(ENV) == '1', 'FO environment must be exactly 1')
    return amp, exe, {**required, ENV: '1'}


def launch_binding(root, work, manifest):
    item, digest = registry(root)
    amp, exe, required = _validate_manifest(root, work, manifest)
    _require(manifest['files'][str(exe)] == item['files'][str(exe)], 'FO manifest main mismatch')
    return {'mode': MODE, 'case': work.name, 'registry_sha256': digest,
            'helper_sha256': _sha(Path(__file__)), 'prach_helper_sha256': PRACH_HELPER_SHA256,
            'main_sha256': item['files'][str(exe)], 'q15_coefficient': amp,
            'environment': required, 'scope': SCOPE}


def verify_log(text):
    clean = re.sub(r'\x1b\[[0-9;]*m', '', text)
    marker = re.compile(r'(?<![A-Za-z0-9_])FO_PHASE_CONTINUOUS(?:_[A-Za-z0-9_]+)?')
    count = 0
    errors = []
    # Do not accept an unflushed, incomplete final record as execution evidence.
    for line in clean.splitlines(keepends=True):
        found = marker.search(line)
        if not found:
            continue
        if not line.endswith('\n') or line[found.start():].strip() != INIT:
            errors.append('Malformed, incomplete or unexpected FO initialization record')
        else:
            count += 1
    if count != 1:
        errors.append('Exactly one FO initialization record required')
    return {'state_verified': not errors, 'errors': errors, 'mode': MODE,
            'initializations': count, 'function_branch_observed': count == 1,
            'scope': SCOPE}


def verify_live(root, work, manifest, text):
    item, digest = registry(root)
    amp, exe, required = _validate_manifest(root, work, manifest)
    binding = manifest['ue_fo_phase_continuous']
    _require(binding['mode'] == MODE and binding['case'] == work.name and
             binding['registry_sha256'] == digest and binding['helper_sha256'] == _sha(Path(__file__)) and
             binding['prach_helper_sha256'] == PRACH_HELPER_SHA256, 'Stale FO launch binding')
    _require(binding['main_sha256'] == item['files'][str(exe)] == manifest['files'][str(exe)] and
             binding['environment'] == required and binding['q15_coefficient'] == amp,
             'FO main/environment/PRACH launch mismatch')
    prach_binding = manifest['ue_prach_linear_amp']
    for key in ('pid', 'start_ticks', 'log_identity'):
        _require(binding[key] == prach_binding[key], 'FO and PRACH process identity mismatch: '+key)
    prach_result = prach.verify_live(root, work, manifest, text)
    _require(prach_result['state_verified'], 'Required registered PRACH execution gate failed')
    pid = prach_result['identity']['pid']
    proc = Path('/proc')/str(pid)
    actual = dict(part.split(b'=', 1) for part in (proc/'environ').read_bytes().split(b'\0') if b'=' in part)
    _require(actual.get(ENV.encode()) == b'1', 'Actual FO environment not enabled')
    result = verify_log(text)
    start = int((proc/'stat').read_text().rsplit(')', 1)[1].split()[19])
    log = work/'radio.log'
    _require(start == binding['start_ticks'] and (proc/'exe').resolve() == exe and
             [log.stat().st_dev, log.stat().st_ino] == binding['log_identity'],
             'FO process/log changed during verification')
    result['identity'] = prach_result['identity']
    result['required_prach_execution_verified'] = True
    return result
