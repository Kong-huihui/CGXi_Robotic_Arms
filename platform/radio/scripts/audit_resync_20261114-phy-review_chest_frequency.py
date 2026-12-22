"""Read-only audit of the applied channel-estimator launcher and source bounds."""
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PREVIEW = ROOT / 'audit_validity_20261114/chest_frequency_preview'
FILES = ('radio_session.py', 'platform_control.py', 'run_link_trial.py', 'verify_ue_control.py')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    hashes = {}
    for name in FILES:
        actual = (ROOT / name).read_bytes()
        candidate = (PREVIEW / name).read_bytes()
        assert actual.replace(b'\r\n', b'\n') == candidate.replace(b'\r\n', b'\n')
        hashes[name] = {'actual_raw_sha256': sha(actual), 'actual_LF_sha256': sha(actual.replace(b'\r\n', b'\n')), 'preview_raw_sha256': sha(candidate)}
        compile(actual, name, 'exec')
    spec = importlib.util.spec_from_file_location('chest_preview_tests', PREVIEW / 'test_preview.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Exercise actual applied files. The prior pre-application AST assertion was
    # a one-old/two-new block count; replace only that assertion after applying.
    module.HERE = ROOT
    original_method = module.Tests.test_actual_manifest_construction_and_ldpc_body

    def applied_block_test(self):
        tree = ast.parse((ROOT / 'radio_session.py').read_text(encoding='utf-8'))
        blocks = [n for n in tree.body if isinstance(n, ast.If) and ast.unparse(n.test) in
                  ('a.ue_ldpc_input_shift is not None', 'a.ue_chest_freq is not None') and
                  any(isinstance(x, ast.Assign) and any(isinstance(y, ast.Subscript) and 'manifest' in ast.unparse(y)
                      for y in x.targets) for x in n.body)]
        self.assertEqual(len(blocks), 2)
        ldpc = next(n for n in blocks if ast.unparse(n.test) == 'a.ue_ldpc_input_shift is not None')
        chest = next(n for n in blocks if ast.unparse(n.test) == 'a.ue_chest_freq is not None')
        self.assertEqual(len(ldpc.body), 2)
        self.assertIn("manifest['files']", ast.unparse(ldpc.body[1]))
        self.assertEqual(len(chest.body), 1)
        self.assertNotIn('libldpc.so', ast.unparse(chest))
        old_tree = ast.parse((PREVIEW / 'radio_session.py').read_text(encoding='utf-8'))
        same = next(n for n in old_tree.body if isinstance(n, ast.If) and ast.dump(n) == ast.dump(ldpc))
        self.assertEqual(ast.dump(same), ast.dump(ldpc))

    module.Tests.test_actual_manifest_construction_and_ldpc_body = applied_block_test
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(module.Tests))
    assert result.wasSuccessful()
    source_path = ROOT / 'audit_vendor_rf/quantization_own_ue_source/openair1/PHY/NR_UE_ESTIMATION/nr_dl_channel_estimation.c'
    source = source_path.read_bytes()
    assert b'#define NO_INTERP 1' in source
    bounds = []
    for first, count in ((0, 273), (144, 129), (0, 234), (0, 5)):
        # Exact active NO_INTERP branch layout: first PRB, N-2 middle, last.
        offsets = [(2458 + 12 * first + 2 * k) % 4096 for k in range(6 * count)]
        outputs = list(range(12 * count))
        pilot_first, pilot_last = 6 * first, 6 * (first + count) - 1
        assert min(offsets) >= 0 and max(offsets) < 4096
        assert pilot_last < 3280 and max(outputs) < 4096
        bounds.append({'first_rb': first, 'count_rb': count, 'pilot_first': pilot_first, 'pilot_last': pilot_last,
                       'rxF_index_min': min(offsets), 'rxF_index_max': max(offsets),
                       'output_complex_samples': len(outputs), 'output_last_index': max(outputs)})
    report = {
        'scope': 'Read-only local review; no SSH, RF, production edits or new binary',
        'passed': True, 'test_groups': result.testsRun, 'actual_root_matches_preview_after_LF_normalization': True,
        'hashes': hashes, 'source': str(source_path.relative_to(ROOT)), 'source_sha256': sha(source), 'active_bounds': bounds,
        'semantic_findings': [
            'Native option defaults to0 and is copied to UE->chest_freq; existing native startup log reports chest-freq value.',
            'Type1/nonzero chest selects six-pilot complex averaging per PRB with NO_INTERP1 and resource_alloc==1 assertion.',
            'At current single layer/port0 delta0, 273/129/234/5RB reads and outputs stay within pilot/4096 buffers. No128RB segmentation occurs.',
            'The live launcher binds actual PID/start/exe/cwd/log descriptors/argv to the already registered PRACH main proof; no invented INIT marker.',
            'Requested0/1 changes only native UE argv plus manifest/gate evidence. Existing PRACH, sync gain, security arguments, LDPC library binding and capture flags remain unchanged.',
            'The average path also omits the interpolation path delay and noise-estimate update. Current SISO does not enter multi-layer MMSE use of nvar, but this is not solely a different interpolation coefficient.',
        ],
        'limits': [
            'Source/static index review is not an RF quality or realtime throughput proof. This gate proves a registered program and actual argument, not a direct read of its in-memory UE field.',
            'Legacy average function unconditionally processes first and last PRBs, so N=1 processes two PRBs; no claim of correctness for one-RB allocations or all MIMO/type0 configurations. Target observed allocations here have N>=5.',
            'A fair initial throughput pair must both keep private LLR capture OFF, the same HARQ setting, same plan, PRACH128, RX1, sync gain2, softwareFO, crypto/profile and MCS cap.',
        ],
    }
    output = HERE / 'chest-frequency-applied-review.json'
    output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'report': str(output), 'sha256': sha(output.read_bytes()), 'test_groups': result.testsRun}))


if __name__ == '__main__':
    main()
