"""Local-only review of the applied UL observation and PUCCH-safe exclusion."""
import ast, hashlib, importlib.util, io, json, re, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
OUT = Path(__file__).with_suffix('.json')

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

def main():
    gate = load('applied_ul_gate', ROOT / 'gnb_ul_outcome_diag.py')
    fixture = load('applied_ul_gate_tests', ROOT / 'audit_validity_20261114/ul_outcome_preview/test_preview.py')
    # Run the existing positive/negative fixtures against actual root launchers/helper.
    fixture.HERE = ROOT
    fixture.gate = gate
    result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(fixture.Tests))
    assert result.wasSuccessful(), (result.failures, result.errors)
    names = ['radio_session.py', 'platform_control.py', 'run_link_trial.py']
    preview = ROOT / 'audit_validity_20261114/ul_lower_band_pucch_fix'
    exact = {n: (ROOT/n).read_text(encoding='utf8') == (preview/n).read_text(encoding='utf8') for n in names}
    assert all(exact.values())
    t = ast.parse((ROOT/'radio_session.py').read_text(encoding='utf8'))
    ns = {'re': re, 'hashlib': hashlib}
    nodes = [n for n in t.body if isinstance(n, ast.FunctionDef) and 'ul_lower_band' in n.name]
    exec(compile(ast.Module(nodes, type_ignores=[]), 'actual_root_functions', 'exec'), ns)
    from rf_channel_plan import NAME, configure_gnb
    old = configure_gnb((ROOT/'private_snapshots/rf_channel_plan/gnb-273-nea2.conf').read_text(encoding='utf8'), NAME)
    assert ns['configure_ul_lower_band_only'](old, False, NAME) == old
    changed = ns['configure_ul_lower_band_only'](old, True, NAME)
    mask = ','.join(str(x) for x in range(135,272))
    assert changed.replace('"'+mask+'"', '"135,136,137,138"', 1) == old
    assert 272 not in set(map(int, mask.split(',')))
    bad = old.replace('"135,136,137,138"', '"135,136,137,138,272"')
    try: ns['configure_ul_lower_band_only'](bad, True, NAME)
    except AssertionError: pass
    else: raise AssertionError('Unexpected baseline blacklist accepted')
    source = ROOT/'audit_resync_20261114/timing/ul_outcome/gNB_scheduler_ulsch.c'
    text = source.read_text(encoding='utf8')
    start = text.index('    /* Default-off metadata only; existing sched_lock')
    end = text.index('    handle_nr_ul_harq(', start)
    original = (text[:start]+text[end:]).removeprefix('#include "oai_ul_outcome_diag.h"\n')
    original_path = ROOT/'audit_vendor_rf/bearer_source_gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c'
    assert original == original_path.read_text(encoding='utf8'), 'Unexpected non-observation source change'
    paths = names + ['gnb_ul_outcome_diag.py', 'audit_resync_20261114/timing/ul_outcome/gNB_scheduler_ulsch.c',
                     'audit_resync_20261114/timing/ul_outcome/oai_ul_outcome_diag.h',
                     'audit_resync_20261114/timing/ul_outcome/install-receipt.json']
    report = {
        'scope': 'Actual local applied files only; no SSH/RF or process action.',
        'passed': True, 'actual_root_existing_test_groups': result.testsRun,
        'normalized_root_equals_corrected_preview': exact,
        'additional_checks': ['OFF exact original config', 'ON only blacklist bytes change',
                              'RB272 preserved', 'Unexpected prior mask rejected',
                              'C source after removing observation block/include equals original exactly'],
        'runtime_binding_review': ['Exact main/source/header/helper SHA', 'Existing registered RLC live identity',
                                   'Actual single env=1', 'Complete single INIT from bound stdout/stderr log',
                                   'PID/start/cwd/executable rechecked'],
        'measurement_limits': ['Counters are whole-process or after5000 callback cumulative, not TCP-window filtered',
                               'Shutdown atomic snapshot may be non-simultaneous',
                               'First100 failed metadata and first success per phase are bounded selection',
                               'SRS shared-grid effects remain an empirical comparison requirement',
                               'Corrected exclusion is an allocation experiment, not a claim of RF band limitation'],
        'source_hashes': {p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths},
    }
    OUT.write_text(json.dumps(report, indent=2)+'\n', encoding='utf8')
    print(json.dumps({'passed': True, 'groups': result.testsRun, 'report': str(OUT),
                      'sha256': hashlib.sha256(OUT.read_bytes()).hexdigest()}))

if __name__ == '__main__': main()
