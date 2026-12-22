"""Local-only, bounded amplitude review. Does not connect to hosts or edit launchers."""
import hashlib
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def case(name):
    p = ROOT / "private_snapshots/recent" / name / "gnb/radio.log"
    words = [(int(a), int(b)) for a, b in re.findall(
        r"DPDKRF_TX_SCALE clipped=(\d+) samples=(\d+)", p.read_text(encoding="utf-8", errors="replace"))]
    m = json.loads((ROOT / "audit_harq_link" / f"{name}-compact-metrics.json").read_text(encoding="utf-8"))
    return {
        "receiver_mbps": m["tcp"]["receiver_mbps"],
        "tcp_retransmits": m["tcp_retransmits"],
        "mcs_rv0_crc": {k: v for k, v in m["first_transmission_mcs"].items() if int(k) >= 17},
        "gnb_transport": m["transport_deltas"]["radio"]["gnb"]["0"],
        "positive_clip_reports": len(words),
        "selected_clipped_words": sum(a for a, b in words),
        "selected_total_words": sum(b for a, b in words),
        "selected_clip_fraction": sum(a for a, b in words) / sum(b for a, b in words),
        "log_sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
    }


def main():
    baseline = int(32767 / 10 ** (26 / 20))
    files = [
        "run_link_trial.py", "radio_session.py",
        "audit_phy_feedback/gnb/openair2/GNB_APP/gnb_config.c",
        "audit_phy_feedback/vendor_gnb/openair2/GNB_APP/gnb_config.c",
        "audit_vendor_rf/amplitude_source_vendor_gnb/openair2/GNB_APP/L1_nr_paramdef.h",
        "audit_timing/gnb/ran/radio/DPDKRF/dpdkrf_oai.c",
        "audit_vendor_rf/amplitude_headroom_current.json",
    ]
    report = {
        "scope": "Local cached source/docs/log review only; no SSH, RF, hardware or launcher modification.",
        "range_origin": {
            "wrapper": "run_link_trial.py:18 choices range(26,37); radio_session.py:133 assert26<=backoff<=36",
            "source": "Both gnb_config.c use int(min(32767/10^(backoff/20),32767)); unsigned option and TX_AMP>300. Integer0..40 pass these arithmetic checks.",
            "vendor_help": "L1_nr_paramdef.h:35 identifies frequency-domain L1 full-scale backoff; default36. No26-specific restriction.",
            "conclusion": "26 and36 are the current experiment-launcher range. No reviewed source or local hardware document establishes26 as a physical PA lower-backoff limit;36 matches vendor default/historical configuration, not a discovered hardware maximum.",
            "hardware_document_limit": "No calibrated conducted/radiated output, PA linearity/max-average-power specification or confirmed RF-box model is present in the reviewed local evidence. Legal source range cannot certify analog operating limits.",
        },
        "amplitudes": [],
        "fixed_point": {
            "gnb_amp9": "Compile-time AMP9 remains unchanged; configured nonzero gNB->TX_AMP supplies the actual downlink RE scale. Changing runtime backoff does not change UE AMP or UL power control.",
            "current_adapter": "int32(source_component)*16, clamp to signed16 independently for I and Q; out-of-place. No integer wrap or larger digital peak is introduced by25/24.",
            "exact_unsaturated_input": [-2048, 2047],
            "frequency_time_distinction": "TX_AMP is frequency-domain RE amplitude. OFDM sum/crest factor can exceed it;1642<2048 does not imply no clipping, and2067>2047 does not imply every time-domain component clips.",
            "waveforms": "Runtime TX_AMP scales PSS/SSS/PBCH/PDCCH/PDSCH and configured DMRS. Thus a change affects acquisition and payload, with digital rounding/clipping preventing perfect proportionality.",
            "risk": "Higher scale can increase adapter clipping distortion and average DAC/RF power despite unchanged int16 peaks, RF TXatt0 and RXgain30. Saturation bounds numbers, not PA average power, compression, RF emissions or receiver FFT/LLR headroom.",
            "unmeasured": "Current clip logging reports only the first8 positive-clipping blocks. No overshoot-energy/EVM distribution or whole-run current business IQ exists here; cannot predict25/24 clipping fraction or analog compression from those counts.",
        },
        "measured": {name: case(name) for name in ["fonocap160", "power163", "cacheoff164"]},
        "interpretation": [
            "TX28 reduces selected-window clipping by more than10x versus26 but MCS19 first-attempt CRC failures rise sharply. Together with no reached MCS20/21, this argues against prioritizing further digital power reduction for this current configuration.",
            "The160/163 comparison is sequential and gNB NIC drops differ. It is evidence of a useful power-sensitive coding threshold, not a calibrated2dB SNR measurement or proof that PA compression is absent at26.",
            "MCS20 at26 has12/153 sampled RV0 CRC failures; MCS21 has93/94, across large and smaller TBs. An extra1dB could be useful for20, but existing evidence cannot promise that1–2dB rescues21.",
            "Current31-frame deterministic HARQ samples are not the full-run BLER population; compare sameMCS/TBS/slot and account for host drops and TCP stalls.",
        ],
        "candidate_review": {
            "priority": "A25dB bounded diagnostic followed by26dB repeat is more informative than another28/30 trial.24 is a second-stage candidate, not an automatic continuation or default.",
            "limits": "This is software feasibility and experimental-value advice only. Unknown RF hardware specifications prevent a verified physical operating-envelope claim. Keeping TXatt0/RXgain30 and sat16 is insufficient to supply that missing guarantee.",
            "minimal_factor": "Own gNB/UE, current validated lower, softwareFO1, fixedRX1, e6, UE AMP unchanged, LDPC8/inputshift0, same TCP1/BBR, same RF gains and MAC/HARQ diagnostics; change only gNB runtime backoff. Do not bundle zero-cache, RLC poll or other patches.",
            "ceiling_choice": "For comparison with160/163 use noMCSceiling identically across conditions. If using cap19 baseline instead, keep19 for the first comparison and do not claim20/21 rescued; a separate cap20/no-cap trial is needed.",
            "duration_and_order": "Suggested reviewable order26-control,25 candidate60s,26-repeat. Escalate24 only after reviewing real CRC/goodput/clip behavior and applicable physical operating limits; do not alter the generic native0..40 allowance.",
            "required_readouts": "ActualTXAMP1842 at25 or2067 at24 in log; nominal RFACK values and active libs unchanged; sameMCS/TBS RV0 CRC, ACK-path failures, selectedclipwindows with censoring caveat, MCS/RB/retry fraction, NIC/core drops, whole60s TCP and rolling/interval behavior.",
            "review_revert": "Worse matchedCRC/feedback, reacquisition failure or more clipping without useful goodput benefit favors returning26. Software logs cannot independently rule out analog compression or establish a universal safe threshold.",
        },
        "source_sha256": {f: sha(f) for f in files},
    }
    for backoff in [36, 30, 28, 26, 25, 24]:
        amp = int(32767 / 10 ** (backoff / 20))
        ratio = amp / baseline
        report["amplitudes"].append({
            "backoff_db": backoff, "tx_amp": amp,
            "amplitude_ratio_to26": ratio,
            "linear_power_ratio_to26": ratio * ratio,
            "ideal_signal_db_relative26": 20 * math.log10(ratio),
            "approx_original26_positive_component_threshold_at_this_scale": 2047 / ratio,
        })
    out = ROOT / "audit_phy_feedback/tx25-24-review.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(out), "sha256": sha(out.relative_to(ROOT)),
                      "amplitudes": report["amplitudes"],
                      "selected_clip_fractions": {k: v["selected_clip_fraction"] for k,v in report["measured"].items()}}, indent=2))


if __name__ == "__main__":
    main()
