"""Bounded synthetic metadata/file tests. No RF, SSH, decoder, or plaintext."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
from metadata import segmentation, decoder_selector, validate_metadata, adapter_request, load_capture


def fixture(mcs=19, a=118896):
    c, k, z, f = segmentation(a, 1)
    g = 235872
    q, remainder = divmod(g // 6, c)
    offset = 0
    segs = []
    for r in range(c):
        e = 6 * (q + (r >= c - remainder))
        segs.append({'r': r, 'E': e, 'R': decoder_selector(e, 1, z), 'llr_offset': offset})
        offset += e
    raw = bytes(2 * g)  # synthetic, never claimed to be a successful decoder input
    m = {'format': 'oai-llr-rv0-v1', 'record_id': 'synthetic-only',
         'input_domain': 'post_unscrambling_pre_deinterleave_int16_le',
         'mcs_table': 0, 'mcs': mcs, 'target_code_rate_x10': {19: 5170, 20: 5670, 21: 6160}[mcs],
         'first_rx': 1, 'rv': 0, 'clear_soft_history': True, 'input_shift': 0,
         'layers': 1, 'Qm': 6, 'decoder_return': 0, 'all_tasks_joined': True,
         'G': g, 'A': a, 'BG': 1, 'C': c, 'K': k, 'Z': z, 'F': f, 'nb_rb': 273,
         'segments': segs, 'first_rE2': c - remainder,
         'llr_bytes': len(raw), 'llr_sha256': hashlib.sha256(raw).hexdigest(),
         'llr_file': 'synthetic-only.llr16', 'online_decode_success': [False] * c,
         'online_processed_segments': 0, 'online_tb_crc_ok': False,
         'online_zero_pdu_rejected': False, 'max_iterations': 8, 'tbslbrm': 0}
    return m, raw


passed = []
for mcs, a in [(19, 118896), (20, 131176), (21, 143400)]:
    m, raw = fixture(mcs, a)
    assert validate_metadata(m)['valid']
    assert adapter_request(m)['fresh_soft_history']
    assert adapter_request(m, 'per_cb_independent_abort')['abort_mode'] == 'per_cb_independent_abort'
    passed.append('accept_metadata_' + str(mcs))

for key, value in [('rv', 2), ('first_rx', 0), ('clear_soft_history', False),
                   ('input_shift', 1), ('layers', 2), ('Qm', 8), ('mcs_table', 1),
                   ('target_code_rate_x10', 9480), ('decoder_return', -1),
                   ('all_tasks_joined', False), ('G', 235871), ('llr_bytes', 0),
                   ('C', 14), ('K', 8447), ('F', 0), ('first_rE2', 0),
                   ('online_processed_segments', 15), ('max_iterations', 0)]:
    m, _ = fixture(); m[key] = value
    try: validate_metadata(m)
    except ValueError: passed.append('reject_' + key)
    else: raise AssertionError(key)

m, _ = fixture(); m['segments'][2]['llr_offset'] += 6
try: validate_metadata(m)
except ValueError: passed.append('reject_wrong_segment_offset')
else: raise AssertionError('segment_offset')

with tempfile.TemporaryDirectory(prefix='oai_llr_contract_') as temp:
    root = Path(temp); m, raw = fixture(); meta = root / 'capture.json'
    (root / m['llr_file']).write_bytes(raw)
    meta.write_text(json.dumps(m), encoding='utf-8')
    assert load_capture(meta)[2]['valid']; passed.append('valid_file_digest')
    (root / m['llr_file']).write_bytes(raw[:-2])
    try: load_capture(meta)
    except ValueError: passed.append('reject_truncated_payload')
    else: raise AssertionError('truncation')
    m['llr_file'] = '../other.llr16'; meta.write_text(json.dumps(m), encoding='utf-8')
    try: load_capture(meta)
    except ValueError: passed.append('reject_path_escape')
    else: raise AssertionError('path_escape')

report = {'passed': len(passed), 'cases': passed,
          'scope': 'Synthetic offline metadata/request/file validation only. No full LDPC decoder or RF was run.',
          'source_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in [Path(__file__), Path(__file__).with_name('metadata.py'),
                                      Path(__file__).with_name('prepare_request.py')]}}
Path(__file__).with_name('test-results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
print(json.dumps(report))
