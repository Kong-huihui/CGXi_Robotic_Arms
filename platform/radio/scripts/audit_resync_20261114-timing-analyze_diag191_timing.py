"""Local-only comparison; no host access or process control."""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).with_name("diag191-timing-and-prach-window.json")


def clusters(values):
    groups = []
    for value in sorted(values):
        if not groups or value - groups[-1][-1] > 1:
            groups.append([value])
        else:
            groups[-1].append(value)
    return [{"start_s": round(v[0], 6), "end_s": round(v[-1], 6), "printed_events": len(v)} for v in groups]


def analyze(case):
    folder = ROOT / "private_snapshots/recent" / case
    logs = {role: (folder / role / "radio.log").read_text(errors="replace") for role in ("gnb", "ue")}
    text = logs["gnb"]
    first = re.search(r"first slot 0: g_rcv_packs (\d+),\s+slot_id (\d+), timestamp (\d+)", text)
    base = int(first[3])
    offset_times = [(int(m[1]) - base) / 122880000 for m in re.finditer(r"error: timestamp \((\d+)\)", text)]
    sn_times = [(int(m[2]) * 256 - base) / 122880000 for m in re.finditer(r"last=(\d+), cur=(\d+);", text)]
    margins = [tuple(map(int, m.groups())) for m in re.finditer(r"DPDKRF_TX_MARGIN calls=(\d+) late=(\d+) min_samples=(-?\d+) max_samples=(-?\d+)", text)]
    iq = [{"direction": m[1], "call": int(m[2]), "samples": int(m[3]), "rms": float(m[4]), "peak": int(m[5])}
          for m in re.finditer(r"DPDKRF_IQ (\w+) call=(\d+) samples=(\d+) rms=([\d.]+) peak=(\d+)", text)]
    bursts = []
    for row in iq:
        if row["direction"] != "RX" or row["rms"] < 10:
            continue
        row = dict(row)
        n = row["call"] - 1
        row.update(inferred_elapsed_s=n / 2000, inferred_relative_frame=(n // 20) % 1024,
                   inferred_slot=n % 20, inferred_raw_timestamp=base + n * 61440)
        bursts.append(row)
    duration = json.loads((folder / "gnb/session.json").read_text())["elapsed"]
    return {
        "log_sha256": {role: hashlib.sha256((folder / role / "radio.log").read_bytes()).hexdigest() for role in logs},
        "session_elapsed_s": duration, "hardware_first_timestamp": base,
        "counts": {
            "gnb_printed_sn_errors": text.count("rx SN error"),
            "gnb_printed_negative_tx_offset": text.count("error: txaddr_offset"),
            "gnb_printed_tx_late_lifetime_capped": text.count("tx data is late"),
            "gnb_prach_jobs_past": text.count("PRACH job is in the past"),
            "gnb_prach_detected": len(re.findall(r"\[RAPROC\].*Initiating RA", text)),
            "ue_prach_generated": logs["ue"].count("placing PRACH"),
            "ue_rar_failed": logs["ue"].count("RAR reception failed"),
        },
        "negative_offset_clusters": clusters(offset_times),
        "printed_sn_clusters": clusters(sn_times),
        "margin_windows": len(margins),
        "margin_late_sum_if_enabled": sum(m[1] for m in margins) if margins else None,
        "margin_min_samples_if_enabled": min((m[2] for m in margins), default=None),
        "iq_rows": len(iq), "gnb_rx_rms_above_10": bursts,
        "slot_alignment_messages": text.count("Aligning to the slot boundary"),
        "rx_short_read_messages": text.count("rx_rf: Asked for"),
        "sampled_rx_lengths": sorted({r["samples"] for r in iq if r["direction"] == "RX"}),
    }


result = {
    "scope": "Local logs and cached source only; no SSH, RF, production edits, or new benchmark",
    "cases": {case: analyze(case) for case in ("gain189", "gain190", "diag191", "long170")},
    "counter_caveats": [
        "SN/error log counts are printed events, not total missing packets; quiet limits censor each burst.",
        "tx data is late is lifetime-capped at eight. Do not compare eight lines as eight actual late writes.",
        "Margin statistics are enabled with IQ diagnostics, so absent margins in other cases are unobserved, not zero.",
        "Hardware-relative times are sample positions, not wall-clock timestamps or measured RF emission times.",
        "stdout/LOG_I buffering interleaves lines; nearest preceding IQ log is not temporal causality evidence.",
    ],
    "diagnostic_observer_effect": {
        "implementation": "iq_diagnostics scans 2*nsamps int16 components with scalar double energy accumulation and five summary statistics, then LOG_I; first ten calls and call%2003==0.",
        "gnb_work": "At 61440 samples: 122880 components/RX and twice that for TX_INPUT+TX. RX periodicity about 1.0015s, TX periodicity depends on burst writes.",
        "measured_execution_latency": None,
        "conclusion": "191 has more error clusters than 189/190. Additional scanning/logging can perturb RU/TX, but causality is unproven. Same error signature exists in successful long170 without IQ diagnostics. 189 has no such errors and still fails all 960 RACH attempts, so these errors cannot explain the common failure alone.",
    },
    "strongest_next_observation": {
        "disable": "Periodic IQ diagnostics and all full-buffer hot-path reductions",
        "ue": "Bound the first few PRACH events: preserve actual frame/slot/start-symbol/preamble/root/k1/amp, generated nonzero span, write relative and hardware timestamps, sample count and lower write return. Copy first, analyze asynchronously; no detection threshold changes.",
        "gnb": "Capture contiguous slot18, target odd-frame slot19, and following even-frame slot0, with actual returned hardware+relative timestamps. Slot19-only capture can miss an out-of-window arrival. Include the detector's exact window and correlation/energy result.",
        "phase_clue": "Both sampled strong gNB RX bursts infer slot0: call54081 => frame656.slot0 at27.04s; call134201 => frame566.slot0 at67.10s. Neither falls within the main SN/offset clusters. This is conditional source-derived geometry, not proof these bursts are PRACH.",
        "inference_conditions": "Adapter RX counter starts at one; every successful gNB read requests61440; epoch first read is frame0.slot0; no extra alignment read or timestamp discontinuity. Cached source supports these and logs show no alignment/short-read message, but next capture must record timestamps directly.",
        "hypothesis_test": "If correlation finds the UE's correct preamble in slot0 rather than configured slot19, investigate transport/TA/epoch arrival alignment. If correct slot19 but wrong/low waveform, inspect amp/generation/control. Do not offset timing or relax thresholds before that distinction.",
    },
}
OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"report": str(OUT), "counts": {k: v["counts"] for k,v in result["cases"].items()},
                  "slot0_bursts": result["cases"]["diag191"]["gnb_rx_rms_above_10"]}))
