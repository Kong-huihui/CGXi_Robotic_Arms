"""Local-only, payload-free reconstruction of the failed service231 test."""
from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent

def read(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))

def main():
    outcome = read("evidence/service231-control/outcome.json")
    tcp = read("evidence/service231-tcp/result.json")
    client = read("evidence/service231-tcp/client.json")
    recovery = read("evidence/service231-recovery/result.json")
    start = tcp["started_unix"]
    report = {
        "case": "service231", "scope": "Independent local failure analysis; no host access or RF actions",
        "primary_result": {k: tcp.get(k) for k in ("requested_seconds", "client_exit", "error", "receiver", "receiver_mbps", "full_window", "dl_target_pass")},
        "acceptance": {"service_full_window": False, "continuity_full_window": False,
                       "three_controlled_recoveries": recovery["passed"], "cleanup": outcome["cleanup"],
                       "upf_buffer": outcome["upf_buffer"], "reason": "UE exited with SIGSEGV before the primary measurement ended"},
        "calibration": {"primary_wrapper_local_start": start,
                        "method": "host wall minus selected pre-RF host_ahead_seconds; not sparse HARQ TU event wall",
                        "limitation": "Pre-RF clock offset has no later drift correction. Supervisor elapsed includes its final cleanup; monitor brackets are sampled at five-second intervals."},
        "radios": {}, "monitors": {},
    }
    for case, role in [("service231", "ue"), ("service231", "gnb"), ("service231-g1", "gnb"), ("service231-g2", "gnb"), ("service231-g3", "gnb")]:
        stem = f"private_snapshots/recent/{case}/{role}/"
        manifest, session = read(stem + "manifest.json"), read(stem + "session.json")
        offset = outcome["pre_rf_clock_calibration"][role]["selected"]["host_ahead_seconds"]
        bound = manifest["maximum_seconds"]
        item = {"maximum_seconds": bound, "manifest_start_host_unix": manifest["started_unix"],
                "manifest_start_local_unix": manifest["started_unix"] - offset,
                **{k: session[k] for k in ("exit", "elapsed", "external_stop", "no_restart")}}
        item["elapsed_minus_bound_seconds"] = session["elapsed"] - bound
        item["approx_supervisor_end_relative_primary_seconds"] = manifest["started_unix"] - offset + session["elapsed"] - start
        report["radios"][f"{case}/{role}"] = item
    for role in ("gnb", "ue"):
        mon = read(f"evidence/service231-control/{role}-continuity-memory.json")
        offset = outcome["pre_rf_clock_calibration"][role]["selected"]["host_ahead_seconds"]
        item = {k: mon[k] for k in ("case", "pid", "start_ticks", "exe_sha256", "boot_id", "samples", "period_seconds", "requested_seconds", "identity_errors", "max_sample_gap_seconds", "ended_reason", "max_rss_kib")}
        item["last_alive_relative_primary_seconds"] = mon["last"]["unix"] - offset - start
        item["first_missing_relative_primary_seconds"] = mon["ended_unix"] - offset - start
        item["rss_first_last_kib"] = [mon["first"]["VmRSS"], mon["last"]["VmRSS"]]
        report["monitors"][role] = item
    intervals = [x["sum"] for x in client["intervals"]]
    zeros = [i for i, x in enumerate(intervals) if x["bytes"] == 0]
    nonzero = [i for i, x in enumerate(intervals) if x["bytes"] > 0]
    report["tcp_intervals"] = {
        "count": len(intervals), "zero_count": len(zeros), "first_zero_index": zeros[0],
        "last_nonzero_index": nonzero[-1], "last_nonzero": intervals[nonzero[-1]],
        "first_zero": intervals[zeros[0]], "last_interval": intervals[-1],
        "qualification": "iperf receiver intervals are not all exactly one second; late 576-byte delivery is not proof that the radio process remained alive",
    }
    patterns = [
        ("rlc_max_retx", "[RLC] max RETX reached on DRB 1"),
        ("rrc_rlc_failure_indication", "Received indication that RLC reached max retransmissions"),
        ("resync", "Starting re-sync"),
        ("sync_private_copy", "DPDKRF_UE_SYNC_IQ_GAIN gain="),
        ("true_rrc_reestablishment_received", "Received RRCReestablishment"),
    ]
    path = ROOT / "private_snapshots/recent/service231/ue/radio.log"
    events, line_count = [], 0
    with path.open(encoding="utf-8", errors="replace") as f:
        for line_count, line in enumerate(f, 1):
            if line_count < 2050000:
                continue
            for name, marker in patterns:
                if marker in line:
                    # No payload, ASN XML, key, or authentication content is retained.
                    events.append({"line": line_count, "event": name})
    report["terminal_log_sequence"] = {"line_count": line_count, "events": events,
        "timing_scope": "These messages have no reliable per-line event wall clock; event order is retained, but no exact TCP-relative timestamp is invented.",
        "interpretation": "RLC max retransmissions triggered RRC recovery; after reacquisition and successful RA, the final log message is receipt of RRCReestablishment. SIGSEGV is independently established by session exit=-11. Exact fault instruction requires the separate crash/backtrace evidence."}
    report["controlled_recoveries"] = [{"index": x["index"], "passed": x["passed"],
       "actual_off_seconds": x["actual_off_seconds"], "recovery_wall_seconds": x["recovery_wall_seconds"]} for x in recovery["cycles"]]
    report["supervisor_expiry_excluded"] = report["radios"]["service231/ue"]["elapsed"] < report["radios"]["service231/ue"]["maximum_seconds"] and report["radios"]["service231/ue"]["exit"] == -11
    assert report["supervisor_expiry_excluded"]
    assert report["monitors"]["ue"]["first_missing_relative_primary_seconds"] < 1700
    assert tcp["full_window"] is False
    destination = HERE / "service231-failure-timeline.json"
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(destination), "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
                      "ue_crash_bracket_seconds": [report["monitors"]["ue"]["last_alive_relative_primary_seconds"], report["monitors"]["ue"]["first_missing_relative_primary_seconds"]],
                      "zero_intervals": len(zeros), "supervisor_expiry_excluded": True}, ensure_ascii=False))

if __name__ == "__main__":
    main()
