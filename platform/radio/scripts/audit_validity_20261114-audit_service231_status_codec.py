"""Exhaustive source-equation check of STATUS ACK_SN, not a radio/C execution test."""
from pathlib import Path
import hashlib, json

R = Path(__file__).resolve().parents[1]
paths = {
    'current_gnb': R/'audit_vendor_rf/rlc_poll_candidate/candidate_v2/nr_rlc_entity_am.c',
    'pre_patch_own': R/'audit_vendor_rf/rlc_poll_candidate/source/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c',
    'vendor_gnb': R/'audit_vendor_rf/bearer_source_vendor_gnb/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c',
    'vendor_ue': R/'audit_vendor_rf/bearer_source_vendor_ue/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c',
    'bit_decoder': R/'audit_vendor_rf/rlc_poll_candidate/source/openair2/LAYER2/nr_rlc/nr_rlc_pdu.c',
    'actual_ue_AM': R/'private_snapshots/service231-crash/ue-nr_rlc_entity_am.c',
    'actual_ue_bit_decoder': R/'private_snapshots/service231-crash/ue-nr_rlc_pdu.c',
}
sources = {k:p.read_text() for k,p in paths.items()}
assert hashlib.sha256(paths['current_gnb'].read_bytes()).hexdigest() == 'c7e79155c61ef553df607765331eea2de2ba0dc13ea71732838fcef20a82e8e4'
encoder_lines = ['buffer[0] = ack_sn >> 14;', 'buffer[1] = (ack_sn >> 6) & 255;', 'buffer[2] |= (ack_sn & 0x3f) << 2;']
for name, source in sources.items():
    if name in ('bit_decoder', 'actual_ue_bit_decoder'):
        assert 'ret = (decoder->buffer[decoder->byte] >> (7 - decoder->bit)) & 1;' in source
        assert 'ret <<= 1;' in source and 'ret |= get_bit(decoder);' in source
    else:
        assert all(s in source for s in encoder_lines)
        assert 'ack_sn = nr_rlc_pdu_decoder_get_bits(&decoder, entity->sn_field_length);' in source

def encode(ack, e1):
    return bytes([ack >> 14, (ack >> 6) & 255, ((ack & 63) << 2) | (e1 << 1)])

def decode(buf, signed_char=False):
    # process_control_pdu consumes D/C(1) and CPT(3) before get_bits(SN18).
    value = 0
    for bit_position in range(4, 22):
        byte = buf[bit_position // 8]
        if signed_char and byte >= 128:
            byte -= 256
        value = (value << 1) | ((byte >> (7 - bit_position % 8)) & 1)
    return value

tested = 0
for ack in range(1 << 18):
    for e1 in (0, 1):
        encoded = encode(ack, e1)
        for signed in (False, True):
            assert decode(encoded, signed) == ack
            tested += 1

examples = [{'ack_sn': n, 'wire_3bytes_hex': encode(n, 0).hex(), 'round_trip': decode(encode(n, 0))}
            for n in (1017, 65535, 65536, 131071, 131072, 196607, 196608, 197592, 197625, 197648, 246736, 262143)]
report = {
    'scope': 'Exact cached source equations checked in Python, including C signed-char bit extraction; not execution of compiled RLC state machine or proof of runtime bytes.',
    'source_provenance': {k:{'path':str(p.relative_to(R)), 'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for k,p in paths.items()},
    'all_current_and_vendor_ACK_header_equations_identical': True,
    'actual_UE_source_binding': {
        'AM_matches_cached_original_own': paths['actual_ue_AM'].read_bytes() == paths['pre_patch_own'].read_bytes(),
        'bit_decoder_matches_cached_original_own': paths['actual_ue_bit_decoder'].read_bytes() == paths['bit_decoder'].read_bytes(),
        'fetch_manifest_sha256': hashlib.sha256((R/'private_snapshots/service231-crash/ue-rlc-source-manifest.json').read_bytes()).hexdigest(),
        'boundary': 'Actual RF-off UE source fetch; this closes source identity, not a disassembly or runtime buffer proof.'},
    'exhaustive': {'ACK_values':262144, 'E1_values':2, 'char_sign_variants':2, 'checks':tested, 'failed':0},
    'examples': examples,
    'simple_truncation_test': {'legitimate_example_ACK197625':encode(197625,0).hex(), 'observed_value_ACK1017':encode(1017,0).hex(),
                               'different_bits_in_first_byte': hex(encode(197625,0)[0] ^ encode(1017,0)[0]),
                               'note':'197625 is an illustrative valid ACK inside the first logged TX window, not an observed original ACK. A bit-loss hypothesis cannot be inferred from the numeric coincidence.'},
    'window_equations': {
        'SN_modulus':262144, 'RX_window':131072, 'TX_next_ack_at_stall':197592, 'TX_next_first':197648,
        'ACK1017_forward_distance_from_TX_next_ack':(1017-197592)%262144,
        'TX_next_forward_distance_at_first_rejection':(197648-197592)%262144,
        'hypothetical_RX_data_SN1016_forward_distance':(1016-197592)%262144,
        'hypothesis':'If gNB RX_Next were197592 and it accepted an in-window spurious future UL SN1016, this SN is65568 ahead yet still inside the legal131072 RX window; a resulting future STATUS could be rejected by UE TX. This is a plausible state-poisoning mechanism, not evidence such a PDU occurred.'},
    'conclusions': [
        'No deterministic 16-bit truncation exists in these18-bit ACK encode/decode equations; all values and E1 bit cases round trip.',
        'The runtime had earlier valid-progress states and occasional stale ACKs above65535/131071/196607, so a universal high-bit loss is also inconsistent with the log history.',
        'The gNB highest-wait-SN patch affects transmit poll selection, while this observed STATUS is gNB receive-side feedback for UE uplink. It did not alter these STATUS equations.',
        'No RLC STATUS payload, bearer identifier in the warning, receiver-window snapshot, or UE compiled bit-decoder disassembly was captured here. Wrong context, wrong bearer, transient corruption and more complex receiver state defects remain unresolved.'
    ],
    'next_readonly_evidence_if_available': ['Inspect the existing UE core DRB1 RLC entity/wait list and decoded STATUS-buffer ownership if preserved.',
        'Actual UE source identity is now closed by the RF-off source fetch; compiled object lineage or core memory can further distinguish a runtime context defect.',
        'For a future explicitly authorized reproduction, bounded metadata-only STATUS ACK/SN/LCID records at gNB encoder and UE decoder would distinguish encoding, transport and context errors without exposing SDU payloads.']
}
out = R/'audit_validity_20261114/service231-rlc-status-codec-audit.json'
out.write_text(json.dumps(report, indent=2)+'\n', encoding='utf8')
print(json.dumps({'path':str(out),'sha256':hashlib.sha256(out.read_bytes()).hexdigest(),'checks':tested,'failed':0,'examples':examples},indent=2))
