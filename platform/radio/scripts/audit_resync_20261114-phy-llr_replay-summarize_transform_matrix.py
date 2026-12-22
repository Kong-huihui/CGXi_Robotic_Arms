"""Summarize the fixed, completed llrcap213 offline matrix without raw LLRs."""
import hashlib
import json
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    root = Path(__file__).resolve().parents[3]
    here = Path(__file__).resolve().parent
    private = root / 'private_snapshots/llr/llrcap213-transformed'
    matrix_path = private / 'matrix-summary.json'
    integrity_path = private / 'original-assets-integrity.json'
    baseline_path = here / 'llrcap213-sanitized-analysis.json'
    matrix = json.loads(matrix_path.read_text())
    integrity = json.loads(integrity_path.read_text())
    baseline = json.loads(baseline_path.read_text())
    base = {r['record_id']: r for r in baseline['records']}
    assert matrix['decoder_calls'] == 80 and len(matrix['rows']) == 40
    assert integrity['unchanged'] and integrity['sha256_before'] == integrity['sha256_after']
    rows = []
    for source in matrix['rows']:
        own, vendor = (source['outcomes'][k] for k in ('own', 'vendor'))
        compared = ('accepted', 'tb_crc_ok', 'zero_pdu_rejected', 'processed_segments',
                    'not_completed_CB_indices', 'iterations', 'output_sha256_if_accepted')
        assert all(own[k] == vendor[k] for k in compared)
        assert own['input_unchanged'] and vendor['input_unchanged']
        if own['accepted'] and source['original_online_accepted']:
            assert own['matches_original_successful_payload'] is True
            assert vendor['matches_original_successful_payload'] is True
        b = base[source['record_id']]['replay']['own']
        rows.append({
            'variant': source['variant'], 'record_id': source['record_id'],
            'mcs': source['mcs'], 'TBS_bits': source['A'],
            'rb_start': source['rb_start'], 'nb_rb': source['nb_rb'],
            'frame': source['frame'], 'slot': source['slot'],
            'baseline_accepted': b['accepted'], 'accepted_both': own['accepted'],
            'not_completed_CB_indices_both': own['not_completed_CB_indices'],
            'iteration_counts_both': own['iterations'],
            'accepted_payload_sha256_both': own['output_sha256_if_accepted'],
            'matches_original_successful_payload': own['matches_original_successful_payload'],
        })
    variants = {}
    for label in matrix['summary_pass_counts_of8']:
        selected = [r for r in rows if r['variant'] == label]
        variants[label] = {
            'pass_count_both': sum(r['accepted_both'] for r in selected),
            'rescued_original_failed_records': [r['record_id'] for r in selected if r['accepted_both'] and not r['baseline_accepted']],
            'regressed_original_passed_records': [r['record_id'] for r in selected if not r['accepted_both'] and r['baseline_accepted']],
            'still_failed_records': [r['record_id'] for r in selected if not r['accepted_both']],
        }
    report = {
        'case': 'llrcap213', 'scope': 'completed offline diagnostic only', 'RF': False,
        'baseline_pass_count_of8': sum(r['replay']['own']['accepted'] for r in baseline['records']),
        'decoder_calls': 80, 'own_vendor_outcome_or_iteration_divergences': 0,
        'original_protected_files': len(integrity['sha256_before']), 'original_assets_unchanged': True,
        'variants': variants, 'records': rows,
        'findings': [
            'Both real decoder libraries agree on all forty identical-input comparisons, including per-CB completion and iteration counts.',
            'Dividing pre-rate-unmatch int16 LLRs by two rescues full273 MCS19 record002; stronger division loses originally successful record000.',
            'Unscaled iteration limits12 and16 both rescue records002 and005. Neither rescues right129 even-slot0 record003 or full273 MCS20 record004.',
            'Record002 recovered payload SHA is identical across shift1/iter8 and unscaled iter12/16 and both libraries.',
            'Record005 reaches reported iteration8 and is accepted with limit12/16. The shared existing decoder/caller treats a return count equal to its maximum as failure, so this is not evidence that its rescue requires iteration9.',
            'The matrix does not support a universal LLR over-saturation explanation or a supplier-only decoder advantage for these exact vectors.',
        ],
        'iteration_boundary_source': [
            {'path': 'audit_timing/ue/ran/openair1/PHY/CODING/nrLDPC_decoder/nrLDPC_decoder.c', 'line': 171, 'condition': 'numIter >= numMaxIter sets abort'},
            {'path': 'audit_timing/ue/ran/openair1/PHY/CODING/nrLDPC_coding/nrLDPC_coding_segment/nrLDPC_coding_segment_decoder.c', 'line': 205, 'condition': 'decodeIterations < numMaxIter required for decodeSuccess'},
        ],
        'limits': matrix['limits'] + [
            'Eight startup-selected records include no MCS21. Success counts are not population BLER estimates.',
            'The rescale operation occurs before deinterleaving/rate-unmatch. It is not identical to the existing live input-shift option applied after combining and before int8 packing.',
            'The exact same unmodified CRC rules were used. Iteration-boundary behavior was observed, not repaired or bypassed.',
            'No throughput, realtime decoder deadline, RF SINR, channel EVM, or known transmitted payload claim follows from this serial offline matrix.',
        ],
        'evidence_sha256': {str(p.relative_to(root)): sha(p) for p in (matrix_path, integrity_path, baseline_path, here / 'offline_transform_matrix.py')},
    }
    output = here / 'llrcap213-transformed-summary.json'
    output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(output), 'sha256': sha(output), 'variants': variants}))


if __name__ == '__main__':
    main()
