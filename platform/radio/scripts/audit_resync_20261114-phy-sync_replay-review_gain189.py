"""Local, read-only source/log review. Writes sanitized compact JSON only."""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
CAND = ROOT / "audit_resync_20261114/timing/sync_private_iq"

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def save(p, value):
    p.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

def main():
    report_path = OUT / "candidate-private-x2-independent-review.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report.setdefault("previous_review_source_sha256", report["candidate_source_sha256"])
    report["candidate_source_sha256"] = sha(CAND / "nr_initial_sync.c")
    report["candidate_header_sha256"] = sha(CAND / "oai_sync_private_iq.h")
    report["patch_sha256"] = sha(CAND / "sync-private-iq.patch")
    report["invariants"].pop("atomic_limit32_bounds_logging_not_scaling", None)
    report["invariants"]["every_sync_attempt_logs_gain_clip_and_peak"] = True
    report["log_revision"] = "Final source removes the 32-log cap; repeated reacquisitions retain fresh scaling/clip evidence. No scaling or decoder semantic change from the earlier reviewed candidate."
    report["limitations"][1] = "The offline harness does not call PBCH. Subsequent actual gain189 logs show real PBCH CRC, MIB and SIB1 success, but no PDU attachment; the requested connected-RLF interruption was not reached."
    report["evidence"] += ["gain189-stage-and-measurement-review.json"] if "gain189-stage-and-measurement-review.json" not in report["evidence"] else []
    save(report_path, report)

    uep = ROOT / "private_snapshots/recent/gain189/ue/radio.log"
    gnp = ROOT / "private_snapshots/recent/gain189/gnb/radio.log"
    ue, gn = uep.read_text(encoding="utf-8", errors="replace"), gnp.read_text(encoding="utf-8", errors="replace")
    stages = {s: ue.count(s) for s in ["DPDKRF_UE_SYNC_IQ_GAIN gain=2", "Initial sync successful", "Cell Detected", "Initial sync: pbch decoded sucessfully", "Got synch:", "SIB1 decoded", "PRACH [UE", "RAR reception failed", "RRC moved into IDLE"]}
    gain_lines = [x for x in ue.splitlines() if "DPDKRF_UE_SYNC_IQ_GAIN gain=2" in x]
    clips = [int(re.search(r"clipped_components=(\d+)", x).group(1)) for x in gain_lines]
    first_events = [x for x in ue.splitlines() if any(key in x for key in ["DPDKRF_UE_SYNC_IQ_GAIN gain=2", "pbch rx ok.", "In synch, rx_offset", "Got synch:", "PRACH [UE"])][:7]
    sources = [
        CAND / "nr_initial_sync.c",
        ROOT / "audit_resync_20261114/timing/source/ue/openair1/SCHED_NR_UE/phy_procedures_nr_ue.c",
        ROOT / "audit_resync_20261114/timing/source/ue/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c",
        ROOT / "audit_resync_20261114/timing/source/ue/openair2/NR_UE_PHY_INTERFACE/NR_IF_Module.c",
        ROOT / "audit_resync_20261114/timing/source/ue/openair2/LAYER2/NR_MAC_UE/nr_ue_procedures.c",
        ROOT / "audit_resync_20261114/timing/source/ue/executables/nr-ue.c",
    ]
    sourceguard = json.loads((ROOT / "audit_resync_20261114/timing/deployed-manifest.json").read_text(encoding="utf-8"))["source_hashes"]
    new_source_base = ROOT / "audit_validity_20261114/source/prach_amplitude/gnb"
    verified = {}
    for relative in ["openair1/PHY/NR_UE_ESTIMATION/nr_ue_measurements.c", "openair2/LAYER2/NR_MAC_UE/nr_ra_procedures.c", "openair2/LAYER2/NR_MAC_UE/nr_ue_power_procedures.c"]:
        p = new_source_base / relative
        observed = sha(p)
        assert observed == sourceguard[relative], relative
        sources.append(p)
        verified[relative] = {"sha256": observed, "matches_actual_ue_sourceguard": True}
    out = {
        "case": "gain189", "analysis_scope": "Local source and complete logs only; no SSH, RF or production mutation",
        "source_sha256": {str(p.relative_to(ROOT)).replace('\\', '/'): sha(p) for p in sources},
        "added_gnb_source_actual_ue_identity": verified,
        "log_sha256": {"ue": sha(uep), "gnb": sha(gnp)}, "counts": stages,
        "gain_clip_max": max(clips) if clips else None,
        "gain_clip_sum": sum(clips), "first_events": first_events,
        "gnb_raproc_detection_count": len(re.findall(r"\[RAPROC\].*Initiating RA procedure", gn)),
        "proof": [
            "Real unchanged PBCH CRC passed, supplying MIB, followed by actual SIB1 decoding; numerical acquisition intervention was effective for this recorded 80MHz run.",
            "Repeated Msg1 generation and RAR reception timeout are not completed random access or PDU attachment. No planned connected-UE interruption/recovery occurred.",
            "After random-access exhaustion, repeated IDLE cell searches returned to the same carrier and reacquired PBCH/SIB1; this differs from security-activated connected-RLF recovery.",
            "INFO PRACH placement logs show generation, not delivery to antenna or gNB reception. Actual PRACH power/P0 and digital power are DEBUG-only and absent in this run."
        ],
        "measurement_chain": [
            {"source": "nr_initial_sync.c:369-372,491-497", "observation": "Private scaled PBCH FFT supplies rsrp_avg; it is converted to local rsrp_db_per_re and adjust_rxgain. Success writes UE adjust_rxgain, timing, cell and CFO fields; it does not write MAC ssb_measurements."},
            {"source": "phy_procedures_nr_ue.c:142-161; NR_IF_Module.c:278-324", "observation": "Ordinary SSB indication sends decoded MIB/SSB geometry/ARFCN/RLM, with no RSRP. L1 measurements use a separate MEAS_IND payload."},
            {"source": "phy_procedures_nr_ue.c:956-1003; nr_ue_procedures.c:1642-1651", "observation": "Normal SSB measurements FFT the original ue->common_vars.rxdata business buffer, then supply MAC ssb_measurements through L1 measurements. This buffer is not modified by private sync gain."},
            {"source": "nr-ue.c:217-226", "observation": "Initial adjust_rxgain reaches hardware only under agc; softwareFO instead uses initial estimated frequency offset, with UL pre-compensation at lines351-365."},
            {"source": "nr_ue_measurements.c:119-140", "observation": "nr_ue_calculate_ssb_rsrp is a pure calculation over frame geometry and input FFT values; no UE/MAC state or measurement indication side effect."},
            {"source": "nr_ue_measurements.c:180-219", "observation": "The business-buffer RSRP is converted to calibrated dBm using configured gain/offset and FFT normalization, then sent by the separate MEAS_IND path. The initial sync private-copy call does not execute this function."},
            {"source": "nr_ra_procedures.c:18-23; nr_ue_power_procedures.c:402-420", "observation": "get_prach_tx_power returns min(Pcmax, target + referenceSignalPower - mac.ssb_measurements[mac.mib_ssb].ssb_rsrp_dBm). This reads the business-buffer MAC measurement, not initial sync rsrp_db_per_re or adjust_rxgain."},
            {"source": "nr_prach.c:35; nr_ue_scheduler.c:1610", "observation": "Actual PRACH generator amplitude is pdu->prach_tx_power supplied by get_prach_tx_power(mac). The separate prach_var->amp=AMP does not prove generator amplitude. Both own and supplier paths use this direct value; the dBm-to-linear interface is a shared separate concern, not a demonstrated regression from sync gain."}
        ],
        "conclusion": "The reviewed complete chain, with new source hashes bound to actual UE sourceguard, does not pass private-sync scaled RSRP to MAC pathloss/PRACH power. No compensating subtraction of 6dB is warranted. This excludes this particular measurement-contamination hypothesis, not all UL amplitude, timing, buffering or RF problems. Runtime PRACH power has not been measured in INFO logs.",
        "timing_caveat": "The gain does not add/remove/reorder samples, and baseline-vs-gain188 replay retained the PSS position; however it changes which valid detection is accepted and can quantize CFO estimates differently. Successful acquisition necessarily initializes timing/CFO used by UL, so it is too strong to claim that every control state is unchanged.",
        "scientific_caveat": "Gain scales signal and noise together and changes effective absolute-metric detector sensitivity; it is not an RF SNR gain and does not bypass CRC or ACK semantics."
    }
    power_keys = ["preambleReceivedTargetPower", "ss-PBCH-BlockPower", "p-Max", "prach-ConfigurationIndex", "msg1-FrequencyStart", "powerRampingStep", "zeroCorrelationZoneConfig", "msg1-SubcarrierSpacing"]
    power_configs = {}
    for case in ["long170", "gain189"]:
        text = (ROOT / f"private_snapshots/recent/{case}/ue/radio.log").read_text(encoding="utf-8", errors="replace")
        cfg = {}
        for key in power_keys:
            match = re.search(r"<" + re.escape(key) + r">(.*?)</" + re.escape(key) + r">", text, re.S)
            cfg[key] = re.sub(r"\s+", " ", match.group(1)).strip() if match else None
        power_configs[case] = cfg
    out["sib1_power_parameters"] = power_configs
    out["listed_sib1_power_parameters_identical_to_long170"] = power_configs["long170"] == power_configs["gain189"]
    out["next_power_evidence_if_needed"] = "A bounded real Msg1 observation should record MAC_RSRP, target, Pcmax, pdu->prach_tx_power and generated waveform peak/energy. INFO51dB sync RSRP is not an appropriate substitute. No current production diagnostic change made."
    save(OUT / "gain189-stage-and-measurement-review.json", out)
    scientific_path = OUT / "sync-private-gain-scientific-review.json"
    scientific = json.loads(scientific_path.read_text(encoding="utf-8"))
    scientific["source_candidate_review"] = "Reviewed final source40d8a6, header5d6e637 and patchff6411; every sync attempt logs gain/clip. See candidate-private-x2-independent-review.json."
    scientific["subsequent_actual_validation"] = {"case": "gain189", "real_pbch_success_count": stages["Initial sync: pbch decoded sucessfully"], "sib1_count": stages["SIB1 decoded"], "pdu_attached": False, "planned_connected_RLF_test_reached": False, "gain_clip_max": max(clips), "report": "gain189-stage-and-measurement-review.json"}
    save(scientific_path, scientific)
    print(json.dumps({"source_sha256": report["candidate_source_sha256"], "counts": stages, "clip_max": out["gain_clip_max"], "gnb_raproc_detection_count": out["gnb_raproc_detection_count"]}, indent=2))

if __name__ == "__main__":
    main()
