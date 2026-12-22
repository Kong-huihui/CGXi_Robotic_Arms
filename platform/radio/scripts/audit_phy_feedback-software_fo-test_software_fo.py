"""Offline guard tests. Never connect to a host, launch RF, or modify launchers."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import ue_software_fo as candidate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
spec = importlib.util.spec_from_file_location('current_control', ROOT / 'verify_ue_control.py')
control = importlib.util.module_from_spec(spec)
spec.loader.exec_module(control)


def record(phase='startup', hz=candidate.NOMINAL):
    values = {'rx_hz': hz, 'tx_hz': hz, 'rate': 1, 'rx_gain': [30] * 4, 'tx_att': [0] * 4, 'trigger': 31}
    return 'DPDKRF_UE_CONTROL_STATE ' + json.dumps({'phase': phase, 'expected': values, 'observed': values,
        'state_verified': True, 'mismatch_mask': 0, 'queued_target': 3, 'completed': 3}) + '\n'


base = record() + 'DPDKRF_RX_SCALE shift=1 digital_gain_db=6.021\nGot synch: hw_slot_offset 11, carrier off -355 Hz\n'
cases = [
    ('nominal_no_hardware_retune', base, True),
    ('permitted_nominal_resync', base + '1freq = 3349380000 3349380000\n' + record('frequency'), True),
    ('unacked_nominal_reset', base + '1freq = 3349380000 3349380000\n', False),
    ('nonnominal_hardware_fo', base + '1freq = 3349380123 3349380123\n' + record('frequency', candidate.NOMINAL + 123), False),
    ('wrong_initial_shift', base.replace('shift=1', 'shift=2'), False),
    ('wrong_later_shift', base + 'DPDKRF_RX_SCALE shift=0\n', False),
    ('after_sync_hook', base + 'DPDKRF_RX_AFTER_TUNE_SHIFT active=1\n', False),
    ('headroom_hook', base + 'DPDKRF_RX_HEADROOM raw_peak=123\n', False),
    ('wrong_rate', base.replace('"rate": 1', '"rate": 0'), False),
    ('wrong_gain', base.replace('[30, 30, 30, 30]', '[29, 29, 29, 29]'), False),
    ('wrong_trigger', base.replace('"trigger": 31', '"trigger": 0'), False),
    ('driver_failure', base + 'DPDKRF_UE_CONTROL_FAILURE\n', False),
    ('no_sync', base.split('Got synch:')[0], False),
    ('missing_startup', base.split('\n', 1)[1], False),
    ('malformed_reply', base + 'DPDKRF_UE_CONTROL_STATE {broken}\n', False),
]
results = []
for name, text, expected in cases:
    result = candidate.verify_nominal_log(text, control.verify)
    assert result['state_verified'] is expected, (name, result)
    results.append({'name': name, 'passed': True, 'expected_verified': expected})

args = SimpleNamespace(ue_software_fo=True, role='ue', ue_control_reliable=True, dpdk_haswell=True,
    driver='rebuilt', ue_driver=None, cont_fo_comp=1, rx_shift=1, rx_headroom=False, rx_after_sync_shift=None,
    rxgain=30, txgain=0, ue_reference=False, gnb_reference=False, reference_current_io=False,
    reference_reliable_v2=False, ue_pipeline_variant=None)
for platform in (False, True):
    candidate.validate_cli(args, platform=platform)
for key, value in [('role', 'gnb'), ('cont_fo_comp', 0), ('cont_fo_comp', 2), ('rx_shift', 2),
                   ('rx_after_sync_shift', 1), ('rx_headroom', True), ('driver', 'installed'),
                   ('ue_control_reliable', False), ('ue_reference', True), ('gnb_reference', True),
                   ('reference_current_io', True), ('reference_reliable_v2', True), ('ue_pipeline_variant', 'old5'),
                   ('rxgain', 29), ('txgain', 1)]:
    wrong = copy.copy(args)
    setattr(wrong, key, value)
    try:
        candidate.validate_cli(wrong)
    except AssertionError:
        results.append({'name': 'reject_cli_' + key + '_' + str(value), 'passed': True})
    else:
        raise AssertionError(('Invalid experiment accepted', key, value))

# Existing hardware-FO gate still accepts the real default-path experiment;
# software-mode hardware-nominal checks must reject that same corrected-LO log.
real = (ROOT / 'private_snapshots/recent/quant149/ue/radio.log').read_text(errors='replace')
assert control.verify(real)['state_verified']
assert not candidate.verify_nominal_log(real, control.verify)['state_verified']
results.append({'name': 'real_hardware_FO_baseline_preserved_and_not_mislabeled_software', 'passed': True})

proof = {'passed': True, 'tests': results, 'no_remote_operations': True,
         'candidate_sha256': hashlib.sha256((HERE / 'ue_software_fo.py').read_bytes()).hexdigest(),
         'base_gate_sha256': hashlib.sha256((ROOT / 'verify_ue_control.py').read_bytes()).hexdigest()}
(HERE / 'test-results.json').write_text(json.dumps(proof, indent=2) + '\n')
print(json.dumps({'passed': True, 'tests': len(results), 'no_remote_operations': True}))
