"""Local-only timestamp-width audit. Reads cached sources/logs; no network or RF."""
from pathlib import Path
import ctypes
import hashlib
import json
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RATE = 122880000
FRAME = 1228800
MASK64 = (1 << 64) - 1
CASES = ("long170", "recovery175", "recovery176", "newband177", "narrow178")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def case_row(case):
    row = {"case": case}
    for role in ("gnb", "ue"):
        path = ROOT / "private_snapshots/recent" / case / role / "radio.log"
        text = path.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"first slot 0: g_rcv_packs (\d+),\s+slot_id (\d+), timestamp (\d+)", text)
        pack, slot, stamp = map(int, m.groups())
        item = {"log_sha256": sha(path), "first_logged_pack_counter": pack,
                "pack_counter_unit": "2048-sample group, eight wire packets" if role == "gnb" else "960-sample wire packet",
                "first_slot": slot, "first_sample_timestamp": stamp,
                "uptime_hours": stamp / RATE / 3600,
                "sample_timestamp_bits": stamp.bit_length(),
                "pack_counter_bits": pack.bit_length(),
                "cell_detected": text.count("Cell Detected"),
                "got_sync": text.count("Got synch:"),
                "sync_requests": text.count("SYNC REQ:")}
        manifest = json.loads((path.parent / "manifest.json").read_text(encoding="utf-8"))
        item["runtime_binary_hashes"] = {Path(k).name: v for k, v in manifest["files"].items()
                                        if ".so" in k or k.endswith(("nr-softmodem", "nr-uesoftmodem"))}
        if role == "gnb":
            sn = re.search(r"rx SN error \d+: sock=0, last=(\d+), cur=(\d+)", text)
            item["first_printed_sn_gap_seconds"] = (int(sn[1]) - pack * 8) / 480000 if sn else None
            ts = re.search(r"error: timestamp \((\d+)\) < slot0_timestamp \((\d+)\)", text)
            item["first_printed_frame_reject_seconds"] = (int(ts[1]) - stamp) / RATE if ts else None
            items = re.findall(r"slot_id (\d+), g_rcv_packs (\d+) \(-?\d+\) diff (-?\d+).*?txadv (-?\d+), cnt (\d+),(\d+)", text)
            item["first_periodic_observations"] = [
                {"hardware_elapsed_s": (int(s) - slot) / 2000, "rx_cursor_diff_samples": int(d),
                 "software_tx_copy_lead_samples": int(a), "lifetime_late_count": int(l), "lifetime_close_count": int(c)}
                for s, p, d, a, l, c in items[:4]]
            item["periodic_counter_caveat"] = "TX lead compares OAI publish time to the software TX copy cursor; it is not an RF emission/deadline measurement."
        row[role] = item
    return row


def arithmetic_model():
    count = 0
    # Mirror declared integer widths and operations, including original signed int result.
    for n in [*range((1 << 32) - 100, (1 << 32) + 101), 3350400002, 5314020001, 5377380001]:
        for bank in range(8):
            wire = n * 8 + bank
            nn = ((wire >> 3) % 600) * 2048
            assert nn == (n * 2048) % FRAME
            tx_wire = (wire + 64) & MASK64
            assert tx_wire - wire == 64
            assert (tx_wire >> 3) - (wire >> 3) == 8
            assert tx_wire & 7 == bank
            count += 1
    anchors = [6861619200000, 10883112960000, 11012874240000]
    anchors += [((1 << bit) // FRAME + d) * FRAME for bit in (32, 35, 42, 43, 44, 48, 53) for d in (-1, 0, 1)]
    writer = 0
    epoch = 0
    for origin in anchors:
        for elapsed in (0, 1, 2048, 61440, FRAME, 1200 * RATE, 86400 * RATE):
            raw = origin + elapsed
            relative = raw - origin
            assert relative == elapsed
            assert origin + relative == raw
            epoch += 1
        for delta in (-245760, -184320, -320, 0, 93, 2048, 61440, FRAME - 1, FRAME, FRAME + 61440):
            c_result = ctypes.c_int32(((origin + delta - origin - 93) & MASK64)).value
            expected = ctypes.c_int32(delta - 93).value
            assert c_result == expected
            writer += 1
    return {"wire_and_ring_cases": count, "epoch_roundtrips": epoch,
            "original_writer_offset_cases": writer, "passed": True,
            "scope": "Exact arithmetic model of cached source types and expressions, not FPGA simulation or live-RF test; original late-prefix rejection is preserved, not fixed."}


def main():
    source_paths = ["dpdkrf_timestamp.h", "audit_timing/mbuf_reuse/current_source/dpdkrf_lib.c",
                    "audit_timing/mbuf_reuse/current_source/OAI_IF/oai_if.c",
                    "audit_timing/gnb/ran/radio/DPDKRF/dpdkrf_oai.c",
                    "audit_timing/gnb/ran/executables/nr-ru.c", "audit_vendor_rf/gnb_ctrl.c"]
    result = {
        "remote_connections": False, "RF_started": False,
        "threshold": {"gnb_2048_sample_group_2p32": 1 << 32, "sample_2p43": 1 << 43,
                      "uptime_hours": (1 << 43) / RATE / 3600,
                      "corresponding_gnb_wire_packet_sequence": 1 << 35},
        "cases": [case_row(c) for c in CASES],
        "source_inventory": [{"path": p, "sha256": sha(ROOT / p)} for p in source_paths],
        "source_findings": [
            "gNB lower reads uint64_t wire sequence, obtains 2048-sample group with >>3, applies modulo600 before int ring offset, copies full uint64_t TX sequence +64.",
            "lastFrameIdxRx/Tx are int64_t; slot_id, rx_stamps_old and slot0_timestamp are uint64_t. Observed sample timestamps use44bits, well below signed64 limit.",
            "Only observed gNB 32bit sequence truncation is logBuf[3] assigned from rxSeqN and printed as %08x; it is diagnostic, not consumed by the TX/ring/time path.",
            "Original writer subtracts absolute timestamps before converting result to int. Crossing2^43 does not alter a small relative difference. Negative prefix/frame rejection remains a separate existing issue.",
            "Adapter RX initializes a64bit atomic origin and returns raw-origin to OAI; TX adds origin back with overflow guard. OAI never receives the long hardware uptime as its initial timestamp.",
            "OAI nr-ru RX/TX timestamp parameters are64bit; within-frame offsets reduce moduloframe before narrowing. No source-level2^43 threshold found in inspected paths.",
            "FPGA internals/RTL are unavailable; the driver48bit protocol mask is not proof that FPGA TX eligibility comparison also has48bits."
        ],
        "arithmetic_model": arithmetic_model(),
        "conclusion": "The2^32 gNB2048-sample-group boundary coincides with2^43 samples and falls in the unobserved15.85h-to24.60h interval. This correlation warrants a board-state discriminator, but inspected host code does not truncate at that boundary. Narrow178 shows positive software-copy lead and no early frame rejection while initial cell search fails, opposing persistent host writer rejection as the sole cause.",
        "next_discriminators": [
            "Compare actual emitted/received IQ and SSB presence, and if separately authorized perform documented board restart with control acknowledgments and proof the hardware sequence restarts; preserve identical legal RF configuration for the comparison.",
            "A successful reset would establish dependence on prior board state, not specifically prove counter overflow: it also resets RF/PLL/DMA/trigger state.",
            "To prove width overflow specifically, obtain FPGA TX-counter/comparator implementation or vendor specification; do not mask transmitted sequence or modify hardware registers speculatively."
        ]}
    out = HERE / "timestamp-width-audit.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"path": str(out), "threshold": result["threshold"], "model": result["arithmetic_model"],
                      "narrow178_gnb": result["cases"][-1]["gnb"]}, indent=2))


if __name__ == "__main__":
    main()
