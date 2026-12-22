"""Read cached sources/logs only; emit a sanitized AMD-header arithmetic audit.

This is a source-equation model, not execution of the production C binary or
generation/transmission of any packet. No network or radio operations exist.
"""
from pathlib import Path
import hashlib
import json
import re
import time

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "audit_validity_20261114/service231-amd-header-codec-audit.json"
UE = ROOT / "private_snapshots/service231-crash/ue-nr_rlc_entity_am.c"
GNB = ROOT / "audit_vendor_rf/rlc_poll_candidate/candidate_v2/nr_rlc_entity_am.c"
CODEC = ROOT / "private_snapshots/service231-crash/ue-nr_rlc_pdu.c"
SDUH = ROOT / "audit_vendor_rf/rlc_poll_candidate/source/openair2/LAYER2/nr_rlc/nr_rlc_sdu.h"
API = ROOT / "audit_vendor_rf/bearer_source_gnb/openair2/LAYER2/nr_rlc/nr_rlc_oai_api.c"
CTOR = ROOT / "audit_vendor_rf/rlc_poll_candidate/source/openair2/LAYER2/nr_rlc/nr_rlc_entity.c"
ULOG = ROOT / "private_snapshots/recent/service231/ue/radio.log"
GLOG = ROOT / "private_snapshots/recent/service231-g3/gnb/radio.log"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def source(p):
    b = p.read_bytes()
    return {"path": p.relative_to(ROOT).as_posix(), "sha256": sha(b)}


def function(text, name):
    m = re.search(r"^.*\b" + re.escape(name) + r"\s*\([^;]*?\)\s*\{", text, re.M)
    assert m, name
    start = text.index("{", m.start())
    # These selected functions have no braces in string literals/comments.
    level = 1
    end = start + 1
    while level:
        level += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[m.start():end], text.count("\n", 0, m.start()) + 1


def put_fields(fields, seed):
    """Exact unsigned-byte shift/write equations in nr_rlc_pdu.c."""
    buf = [seed] * 6
    byte = bit = 0
    for value, count in fields:
        x = 1 << (count - 1)
        for _ in range(count):
            buf[byte] = ((buf[byte] << 1) | bool(value & x)) & 255
            bit += 1
            if bit == 8:
                byte += 1
                bit = 0
            x >>= 1
    assert bit == 0
    return bytes(buf[:byte])


def header(sn, si, poll, so=1, seed=0):
    fields = [(1, 1), (0, 1), (si >> 1, 1), (si & 1, 1), (0, 2), (sn, 18)]
    if si & 2:
        fields.append((so, 16))
    b = bytearray(put_fields(fields, seed))
    if poll:
        b[0] |= 0x40
    return bytes(b)


def decode18_three(b0, b1, b2, signed):
    # Byte-aligned reduction of the actual get_bit/get_bits loop after six
    # DC/P/SI/reserved bits. Each byte's selected bits are masked as in C.
    if signed:
        b0 = b0 - 256 if b0 >= 128 else b0
        b1 = b1 - 256 if b1 >= 128 else b1
        b2 = b2 - 256 if b2 >= 128 else b2
    return ((b0 & 3) << 16) | ((b1 & 255) << 8) | (b2 & 255)


def main():
    started = time.monotonic()
    us = UE.read_text(encoding="utf8")
    gs = GNB.read_text(encoding="utf8")
    codec = CODEC.read_text(encoding="utf8")
    assert "encoder->buffer = (unsigned char *)buffer;" in codec
    assert "ret = (decoder->buffer[decoder->byte] >> (7 - decoder->bit)) & 1;" in codec
    assert "int sn;" in SDUH.read_text(encoding="utf8")
    comparisons = []
    for name in ("compute_pdu_header_size", "serialize_sdu", "include_poll", "resegment",
                 "generate_tx_pdu", "generate_retx_pdu", "nr_rlc_entity_am_recv_pdu"):
        uf, ul = function(us, name)
        gf, gl = function(gs, name)
        assert uf == gf, name
        comparisons.append({"function": name, "ue_line": ul, "gnb_line": gl,
                            "exact_function_text_equal": True, "function_text_sha256": sha(uf.encode())})
    assert "buffer[0] |= 0x40;" in function(us, "include_poll")[0]
    assert "sdu->sdu->sn = entity->tx_next;" in function(us, "generate_tx_pdu")[0]
    assert "serialize_sdu(entity, sdu, buffer, size, p)" in function(us, "generate_retx_pdu")[0]
    assert "*next = *sdu;" in function(us, "resegment")[0]

    # All 18-bit SN values, all SI and P states, signed/unsigned char decode.
    # The pack equation is the exact completed-three-byte result of the C
    # bit writer; literal bit-writer seed/segment boundaries are tested below.
    vectors = 0
    for sn in range(1 << 18):
        for si in range(4):
            for poll in range(2):
                b0 = 0x80 | (poll << 6) | (si << 4) | (sn >> 16)
                b1, b2 = (sn >> 8) & 255, sn & 255
                for signed in (False, True):
                    assert decode18_three(b0, b1, b2, signed) == sn
                assert b0 & 12 == 0
                vectors += 1
    literal_tests = 0
    boundaries = (0, 1, 1016, 1017, 4095, 4096, 65535, 65536, 131071, 131072,
                  196607, 196608, 197592, 197624, 197625, 262143)
    for sn in boundaries:
        for si in range(4):
            for poll in range(2):
                for so in (1, 255, 256, 65535):
                    expected = bytes((0x80 | poll << 6 | si << 4 | sn >> 16,
                                      (sn >> 8) & 255, sn & 255))
                    if si & 2:
                        expected += so.to_bytes(2, "big")
                    for seed in range(256):
                        actual = header(sn, si, poll, so, seed)
                        assert actual == expected
                        literal_tests += 1

    raw = ULOG.read_bytes()
    configs = []
    for m in re.finditer(rb"<RLC-BearerConfig>.*?</RLC-BearerConfig>", raw, re.S):
        block = m.group()
        def number(name):
            z = re.search(rb"<" + name + rb">(\d+)</" + name + rb">", block)
            return int(z[1]) if z else None
        def snlen(direction):
            z = re.search(rb"<" + direction + rb"-AM-RLC>.*?<sn-FieldLength>\s*<size(\d+)/>.*?</"
                          + direction + rb"-AM-RLC>", block, re.S)
            return int(z[1]) if z else None
        row = {"byte_offset": m.start(), "line": raw.count(b"\n", 0, m.start()) + 1,
               "lcid": number(b"logicalChannelIdentity"), "drb": number(b"drb-Identity"),
               "srb": number(b"srb-Identity"), "ul_sn_bits": snlen(b"ul"), "dl_sn_bits": snlen(b"dl")}
        assert row["ul_sn_bits"] == row["dl_sn_bits"] == (18 if row["drb"] else 12)
        configs.append(row)
    assert len(configs) == 36
    latest = {r["lcid"]: r for r in configs}
    glog = GLOG.read_bytes()
    qos = []
    for m in re.finditer(rb"created new DRB (\d+) for QFI (\d+) \(5QI (\d+)\)", glog):
        qos.append({"drb": int(m[1]), "qfi": int(m[2]), "five_qi": int(m[3]),
                    "line": glog.count(b"\n", 0, m.start()) + 1, "byte_offset": m.start()})
    assert [(q["drb"], q["qfi"], q["five_qi"]) for q in qos] == [(1, 1, 9), (2, 2, 7), (3, 3, 8)]
    report = {
        "schema": 1, "case": "service231", "method": "cached-source audit and offline Python source-equation arithmetic; no compiled-C or on-air test",
        "operations": {"network": False, "radio": False, "production_changes": False, "packet_injection": False},
        "source_bindings": [source(p) for p in (UE, GNB, CODEC, SDUH, API, CTOR, ULOG, GLOG)],
        "exact_ue_current_gnb_function_comparisons": comparisons,
        "header_layout": {"byte0": "D/C[7], P[6], SI[5:4], reserved[3:2], SN[17:16][1:0]",
                          "byte1": "SN[15:8]", "byte2": "SN[7:0]",
                          "nonfirst_segment_bytes3_4": "SO[15:0]; leaves all three SN bytes unchanged",
                          "poll_update": "OR 0x40 only; cannot clear SN bits1:0"},
        "path_findings": [
            "New transmission assigns int SDU.sn from int tx_next modulo 1<<18; no uint16_t cast in audited path.",
            "New and retransmitted PDUs both use exactly the same serialize_sdu; header is rebuilt, not a separate retransmission codec.",
            "Resegmentation shares the same SDU pointer/SN using *next=*sdu, changing size, SO and SI only.",
            "Completed-byte unsigned-char left shifts discard initial buffer contents after eight bits; payload copy starts at encoder.byte (3 or 5).",
            "After serialization new-TX code updates counters/time statistics and logs; it does not rewrite the AMD header.",
            "Current gNB decoder skips exactly the two reserved bits for SN18, then accumulates all 18 bits into int.",
        ],
        "arithmetic_results": {"all_sn_si_poll_vectors": vectors, "signed_unsigned_decode_assertions": vectors * 2,
                               "literal_bitwriter_seed_so_boundary_vectors": literal_tests, "failures": 0,
                               "elapsed_seconds": time.monotonic() - started},
        "numeric_example_not_captured_packet": {
            "candidate_sn": 197624, "hex_sn": hex(197624), "low16": 197624 & 65535,
            "unsegmented_no_poll_18bit_header": header(197624, 0, 0).hex(),
            "low16_sn_18bit_header": header(1016, 0, 0).hex(),
            "unsegmented_poll_18bit_header": header(197624, 0, 1).hex(),
            "segmented_middle_so256_poll_header": header(197624, 3, 1, 256).hex(),
            "if_18bit_header_misdecoded_as_12bit_sn": ((0x83 & 15) << 8) | 0x03,
            "mismatch_note": "A 12-bit decoder reads SN771 and consumes two header bytes here, not SN1016. This arithmetic alone cannot exclude other context/buffer corruption."
        },
        "actual_ue_received_rrc": {"total_rlc_bearer_config_blocks": len(configs), "all_matched": True,
                                   "latest_by_lcid": [latest[k] for k in sorted(latest)],
                                   "no_later_rlc_bearer_config_before_failure": True,
                                   "evidence_scope": "received ASN.1 configuration log, not a live dump of each entity's heap fields"},
        "actual_gnb_g3_qos_creation": qos,
        "configuration_source_chain": {
            "nr_rlc_oai_api_c_lines": "113-126 LCID table selects entity; 800-804 require equal UL/DL SN enum; 818-832 maps LCID to DRB and creates with decoded length",
            "nr_rlc_entity_c_lines": "92-97 stores length, accepts only12/18, calculates modulus/window; no16-bit mode",
            "qfi_scope": "QFI selects SDAP/DRB mapping; it is not an alternative AMD SN bit-length selector in the audited RLC receive path",
            "limits": "Cached API/constructor provenance, not freshly disassembled current binary; bad entity routing or memory corruption is not excluded by configuration logs."
        },
        "conclusion": "No deterministic high-two-bit truncation or overwrite was found in the applicable AMD new/retransmitted/segmented codec paths. Received231 DRB configurations agree on18bits; ordinary12bit mismatch would not produce the proposed1016 from197624.",
        "not_proven": [
            "No actual AMD SN197624 or1016 and no associated three header bytes were captured at the231 fault.",
            "The numerical low16 correspondence is a hypothesis, not evidence that an AMD PDU caused ACK1017.",
            "STATUS warnings omit entity/LCID; assigning every repeatedACK toDRB1 from proximity alone is unjustified.",
            "This does not exclude data corruption elsewhere, wrong entity/context routing, stale state, or latent races."
        ]
    }
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    print(json.dumps({"output": str(OUT), "sha256": sha(OUT.read_bytes()), "vectors": vectors,
                      "literal_boundary_vectors": literal_tests, "elapsed_seconds": report["arithmetic_results"]["elapsed_seconds"]}))


if __name__ == "__main__":
    main()
