"""Strict, offline-only first-transmission capture contract.

This module does not decode or contact a host. A version-specific C adapter must
construct its own OAI structures; the old supplier ABI has per-segment fields
where the current interface has E/E2/R/R2, so raw struct casting is forbidden.
"""
from pathlib import Path
import hashlib
import json
import re

MAX_G = 400000
RATE = {19: 5170, 20: 5670, 21: 6160}
Z_VALUES = tuple(sorted({i * 2 ** j for i in range(2, 17) for j in range(8)
                         if i * 2 ** j <= 384}))


def integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{name}: expected integer in [{low}, {high}]')
    return value


def segmentation(a, bg):
    """Exact relevant integer behavior of cached OAI nr_segmentation.c."""
    b = a + (16 if a <= 3824 else 24)
    kcb = 8448 if bg == 1 else 3840
    c = 1 if b <= kcb else (b + kcb - 25) // (kcb - 24)
    bprime = b if c == 1 else b + 24 * c
    kprime = bprime // c
    kb = 22 if bg == 1 else 10 if b > 640 else 9 if b > 560 else 8 if b > 192 else 6
    z = next(z for z in Z_VALUES if kb * z >= kprime)
    k = (22 if bg == 1 else 10) * z
    return c, k, z, k - kprime


def decoder_selector(e, bg, z):
    """RV0/round0 selector; this is not the MCS code rate."""
    rate = ((22 if bg == 1 else 10) * z) / (min(e, (66 if bg == 1 else 50) * z) + 2 * z)
    if bg == 1:
        return 13 if rate < .6667 else 23 if rate < .8889 else 89
    return 15 if rate < .3333 else 13 if rate < .6667 else 23


def validate_metadata(m):
    if not isinstance(m, dict) or m.get('format') != 'oai-llr-rv0-v1':
        raise ValueError('Unsupported capture format')
    if m.get('input_domain') != 'post_unscrambling_pre_deinterleave_int16_le':
        raise ValueError('Ambiguous LLR input domain or endian')
    if not isinstance(m.get('record_id'), str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,96}', m['record_id']):
        raise ValueError('Invalid record_id')
    if m.get('mcs_table') != 0 or m.get('mcs') not in RATE or type(m.get('mcs')) is not int:
        raise ValueError('Only table0 MCS19/20/21 is in this diagnostic scope')
    if m.get('target_code_rate_x10') != RATE[m['mcs']]:
        raise ValueError('MCS/code-rate table mismatch')
    if m.get('first_rx') != 1 or m.get('rv') != 0 or m.get('clear_soft_history') is not True:
        raise ValueError('HARQ history cannot be reconstructed from this capture')
    if m.get('input_shift') != 0 or m.get('layers') != 1 or m.get('Qm') != 6:
        raise ValueError('Baseline requires inputshift0, one layer and64QAM')
    if m.get('decoder_return') != 0 or m.get('all_tasks_joined') is not True:
        raise ValueError('Capture is not from the normal joined completion point')
    g = integer(m.get('G'), 'G', 6, MAX_G)
    a = integer(m.get('A'), 'A', 24, 300000)
    integer(m.get('nb_rb'), 'nb_rb', 1, 273)
    bg = integer(m.get('BG'), 'BG', 1, 2)
    c = integer(m.get('C'), 'C', 1, 32)
    k = integer(m.get('K'), 'K', 1, 8448)
    z = integer(m.get('Z'), 'Z', 2, 384)
    filler = integer(m.get('F'), 'F', 0, k - 1)
    if (c, k, z, filler) != segmentation(a, bg):
        raise ValueError('CB segmentation metadata does not match A/BG')
    if a % 8 or k % 8 or filler % 8:
        raise ValueError('Non-byte-aligned segmentation is outside replay scope')
    if g % 6:
        raise ValueError('G not divisible by layers*Qm')
    q, rem = divmod(g // 6, c)
    first_big = c - rem
    expected_e = [6 * (q + (r >= first_big)) for r in range(c)]
    segments = m.get('segments')
    if not isinstance(segments, list) or len(segments) != c:
        raise ValueError('Missing exact per-CB metadata')
    offset = 0
    for r, seg in enumerate(segments):
        if not isinstance(seg, dict) or seg.get('r') != r or seg.get('E') != expected_e[r] or seg.get('llr_offset') != offset:
            raise ValueError('Wrong CB index/E/LLR offset')
        if seg.get('R') != decoder_selector(expected_e[r], bg, z):
            raise ValueError('Wrong RV0 decoder lookup selector')
        offset += seg['E']
    if offset != g or m.get('first_rE2') != first_big:
        raise ValueError('G/E2 boundary mismatch')
    if m.get('llr_bytes') != 2 * g:
        raise ValueError('Wrong LLR byte count')
    if not isinstance(m.get('llr_sha256'), str) or not re.fullmatch('[0-9a-f]{64}', m['llr_sha256']):
        raise ValueError('Missing payload digest')
    bits = m.get('online_decode_success')
    if not isinstance(bits, list) or len(bits) != c or any(type(x) is not bool for x in bits):
        raise ValueError('Invalid online completion bitmap')
    if m.get('online_processed_segments') != sum(bits):
        raise ValueError('Joined segment counter/bitmap disagreement')
    if type(m.get('online_tb_crc_ok')) is not bool or type(m.get('online_zero_pdu_rejected')) is not bool:
        raise ValueError('Missing final TB outcome')
    integer(m.get('max_iterations'), 'max_iterations', 1, 64)
    integer(m.get('tbslbrm'), 'tbslbrm', 0, 2 ** 32 - 1)
    # This checks internal consistency, not whether the RF sample was genuine.
    return {'valid': True, 'C': c, 'G': g, 'input_bytes': 2 * g,
            'scope': 'Metadata consistency only; no LDPC decoding performed'}


def load_capture(meta_path):
    path = Path(meta_path).resolve(strict=True)
    m = json.loads(path.read_text(encoding='utf-8'))
    summary = validate_metadata(m)
    leaf = m.get('llr_file')
    if not isinstance(leaf, str) or not re.fullmatch(r'[A-Za-z0-9_-]+\.llr16', leaf):
        raise ValueError('Capture must reference a simple local payload leaf')
    payload = path.parent / leaf
    if payload.is_symlink() or payload.resolve(strict=True).parent != path.parent:
        raise ValueError('Unexpected payload path')
    raw = payload.read_bytes()
    if len(raw) != m['llr_bytes'] or hashlib.sha256(raw).hexdigest() != m['llr_sha256']:
        raise ValueError('Payload byte-count/digest mismatch')
    return m, raw, summary


def adapter_request(m, mode='whole_tb_shared_abort'):
    validate_metadata(m)
    if mode not in ('whole_tb_shared_abort', 'per_cb_independent_abort'):
        raise ValueError('Unknown diagnostic abort mode')
    return {'contract': 'oai-llr-replay-v1', 'capture_record_id': m['record_id'],
            'llr_sha256': m['llr_sha256'], 'abort_mode': mode,
            'fresh_soft_history': True, 'public_oai_struct_abi': 'adapter_version_specific',
            'parameters': {k: m[k] for k in ('G', 'A', 'BG', 'C', 'K', 'Z', 'F',
                                             'Qm', 'layers', 'mcs', 'nb_rb', 'rv', 'tbslbrm', 'max_iterations',
                                             'input_shift', 'segments')},
            'required_response': ['decoder_source_commit', 'decoder_library_sha256',
                                  'compiler_isa', 'input_sha256', 'per_cb_crc',
                                  'per_cb_iterations', 'tb_crc_ok', 'zero_pdu_rejected',
                                  'decoded_output_sha256', 'elapsed_ns'],
            'warning': 'No decoder executed. An adapter must verify input digest, use its own ABI, run CB and global TB CRC, and expose no decoded payload.'}
