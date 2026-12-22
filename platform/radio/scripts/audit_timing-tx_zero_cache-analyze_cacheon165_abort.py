"""Local source/log review only; no SSH, deployment, or RF operations."""
from pathlib import Path
import collections
import hashlib
import json
import re

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reorder_model(timestamps, zero_write=False, step=61440):
    """Sequential completion abstraction of the actual queue matching rule.

    Models zero-result advancement, finite queue and timestamp tolerance only;
    this is not a reproduction of the real threaded incident.
    """
    next_ts = timestamps[0]
    queue = []
    max_pending = 0
    writes = 0
    for ts in timestamps:
        if abs(ts - next_ts) < 100:
            writes += 1
            result = 0 if zero_write else step
            next_ts = ts + step  # unconditional in common_lib.c
            assert (result if result else step) == step
        else:
            if len(queue) == 20:
                return dict(full=True, next_ts=next_ts, rejected_ts=ts,
                            writes=writes, max_pending=max_pending)
            queue.append(ts)
        found = True
        while found:
            found = False
            for i, pending in enumerate(queue):
                if abs(pending-next_ts) < 100:
                    queue.pop(i)
                    writes += 1
                    next_ts = pending + step
                    found = True
                    break
        max_pending = max(max_pending, len(queue))
    return dict(full=False, next_ts=next_ts, writes=writes,
                max_pending=max_pending, pending=len(queue))


def model_checks():
    n = 61440
    results = {
        "ordered_100_writes_all_lower_return_zero": reorder_model([i*n for i in range(100)], True),
        "one_order_swap_recovers": reorder_model([0, 2*n, n] + [i*n for i in range(3,100)]),
        "one_missing_timestamp_fills_20": reorder_model([0] + [i*n for i in range(2,24)]),
        "persistent_99_sample_discontinuity_accepted": reorder_model([0] + [i*n+99 for i in range(1,100)]),
        "persistent_100_sample_discontinuity_blocks": reorder_model([0] + [i*n+100 for i in range(1,24)]),
    }
    assert not results["ordered_100_writes_all_lower_return_zero"]["full"]
    assert results["ordered_100_writes_all_lower_return_zero"]["writes"] == 100
    assert results["one_order_swap_recovers"]["writes"] == 100
    assert results["one_missing_timestamp_fills_20"]["full"]
    assert not results["persistent_99_sample_discontinuity_accepted"]["full"]
    assert results["persistent_100_sample_discontinuity_blocks"]["full"]
    return results


def log_analysis(case, role):
    path = ROOT / f"private_snapshots/recent/{case}/{role}/radio.log"
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    epoch_match = re.search(r"first slot 0:.*timestamp (\d+)", text)
    epoch = int(epoch_match.group(1)) if epoch_match else None
    bounds = []
    sns = []
    for number, line in enumerate(lines, 1):
        m = re.search(r"txaddr_offset (-?\d+), slot0_timestamp \((\d+)\), timestamp \((\d+)\)", line)
        if m:
            offset, origin, timestamp = map(int, m.groups())
            bounds.append(dict(line=number, offset=offset, origin=origin,
                               timestamp=timestamp, origin_minus_timestamp_ms=(origin-timestamp)/122880,
                               write_hardware_seconds_after_first_slot0=(timestamp-epoch)/122880000))
        m = re.search(r"rx SN error \d+: sock=0, last=(\d+), cur=(\d+);", line)
        if m and role == "gnb":
            last, current = map(int, m.groups())
            sns.append(dict(line=number, missing=current-last-1,
                            hardware_seconds_after_first_slot0=(current*256-epoch)/122880000))
    strings = {
        "rf_write_zero": "Failed to write to RF: wrote 0",
        "ul_config_inconsistent": "Error in ul config consistency",
        "inactive_harq_context": "called but no active cw",
        "rate_matching_filler_guard": "invalid parameters (Foffset",
        "write_queue_full": "Write queue full",
        "tx_short": "dpdklib: tx error ",
        "zero_cache_fallback": "DPDKRF_GNB_TX_ZERO_CACHE fallback=",
        "allocation_failure": "rte_pktmbuf_alloc 364",
    }
    matches = {key: [i for i,line in enumerate(lines,1) if value in line]
               for key,value in strings.items()}
    return dict(file=str(path.relative_to(ROOT)), sha256=sha(path),
                first_slot0_hardware_timestamp=epoch,
                matching_line_numbers=matches,
                bounds=bounds, visible_sn_events=sns,
                zero_cache_proof_lines=[line for line in lines if "DPDKRF_GNB_TX_ZERO_CACHE" in line],
                limits=["Log order mixes asynchronous OAI collectors and buffered driver printf.",
                        "Hardware-relative time is derived from packet/sample counters, not wall/RF deadline proof.",
                        "Quiet hot-path logs are rate limited; visible counts are not total error counts."])


def transport(case):
    data = json.loads((ROOT / f"evidence/{case}-tcp/result.json").read_text(encoding="utf-8"))
    result = {"case":case, "full_window":data["full_window"],
              "requested_seconds":data["requested_seconds"],
              "receiver_mbps":data["receiver_mbps"],
              "started_unix":data["started_unix"], "roles":{}}
    for role in ["gnb", "ue"]:
        before = data["transport_before"].get(role, {})
        after = data["transport_after"].get(role, {})
        try:
            b = before["ports"]["0"]["stats"]["/ethdev/stats"]
            a = after["ports"]["0"]["stats"]["/ethdev/stats"]
            result["roles"][role] = {k:a[k]-b[k] for k in
                ["ipackets","opackets","imissed","rx_nombuf","ierrors","oerrors"]}
        except KeyError:
            result["roles"][role] = {"after_unavailable":True}
    b = data["transport_before"]["radio_threads"]["gnb"]
    a = data["transport_after"]["radio_threads"]["gnb"]
    if "threads" in b and "threads" in a:
        elapsed = (a["sample_mono_ns"]-b["sample_mono_ns"])/1e9
        bthreads = {(t["tid"],t["start_ticks"]):t for t in b["threads"]}
        rows=[]
        for current in a["threads"]:
            old=bthreads.get((current["tid"],current["start_ticks"]))
            if old and current["comm"] in ["lcore-worker-4","L1_tx_thread","ru_thread","L1_rx_thread"]:
                rows.append(dict(comm=current["comm"], tid=current["tid"],
                    duration_seconds=elapsed,
                    runtime_seconds=(current["schedstat_runtime_ns"]-old["schedstat_runtime_ns"])/1e9,
                    run_delay_seconds=(current["schedstat_run_delay_ns"]-old["schedstat_run_delay_ns"])/1e9,
                    timeslices=current["schedstat_timeslices"]-old["schedstat_timeslices"],
                    affinity=current["affinity"], policy=current["scheduler"]))
        result["gnb_thread_deltas"]=rows
    result["thread_limit"]="UE process exited before the after snapshot; no UE incident scheduling proof. gNB interval includes post-UE-abort tail."
    return result


def source_review():
    files = [
        "audit_vendor_rf/ue_shared_reference/radio/COMMON/common_lib.c",
        "audit_vendor_rf/ue_shared_reference/radio/COMMON/common_lib.h",
        "audit_vendor_rf/vendor_ue_native_common/common_lib.c",
        "audit_timing/ue/ran/executables/nr-ue.c",
        "audit_phy_feedback/vendor_ue/executables/nr-ue.c",
        "audit_vendor_rf/ue_shared_reference/common/utils/barrier/barrier.c",
        "audit_vendor_rf/ue_pair_reliable_compat/ue_tx_layout_preview/oai_if.c",
    ]
    return {
        "cached_sources": {name:sha(ROOT/name) for name in files},
        "findings": [
            "Fatal is UE writerEnqueue capacity assertion, common_lib.c:180; WRITE_QUEUE_SZ=20, MAX_GAP=100 samples.",
            "Normal queue matching and nextTS changes are under mutex_write. Queue active/pointer fields use mutex_store. No unprotected normal-run nextTS access was identified.",
            "Lower write returning zero is logged but nextTS still advances; zero is also converted to nsamps on return. Thus failed RF write alone does not stop dequeue advancement.",
            "Supplier uses the same finite queue, timestamp tolerance, unconditional advancement and zero-result masking. Own initialization moves mutex initialization to load time, locks initDone allocation and dynamically allocates txp; these do not explain a failure after 90 seconds.",
            "Own/supplier nr-ue.c share two UL actor dispatch by slot parity, previous-slot barrier sequencing, and next-barrier release before PHY/RU_write. The whole-file differences are declaration/data-layout access and pipeline logging, not scheduling semantics.",
            "A normal blocked actor cannot permit unlimited future actors to pass an intact previous-slot barrier chain. Sustained queue accumulation needs an unmatched timestamp/discontinuity, lost/cross-generation callback, or broken ordering; the current logs do not expose the first unmatched nextTS.",
            "Shared dynamic_barrier_update overwrites a pending callback if reused before its joins finish; it carries no generation identity or pending-callback assertion. This is a demonstrated source-level vulnerability under excessive lag, not proof that cacheon165 executed it; ring-size definition is not in the local cache.",
            "Driver bounds rejection precedes paired-layout offset conversion. Observed millisecond-to-hundreds-of-ms lag cannot be explained by the 1473-sample (~12us) layout correction alone.",
            "The observed Foffset>E error has the RX rate-unmatching log format and returns -1 before its copy loop. Its occurrence after stale-context warnings is compatible with a secondary context/resource mismatch; not proof of prior memory corruption.",
        ],
        "next_step_without_blind_fix": [
            "At the first reorder mismatch, capture supplied timestamp, nextTS, nsamps, flags, actor identity and pending queue timestamp range to a bounded asynchronous record, then retain the existing assert.",
            "At dynamic_barrier_update, record whether a previous callback is still pending plus its generation; this distinguishes a lost barrier generation from a write timestamp discontinuity.",
            "Correlate these first anomalies with UL PHY start/end, DL CRC completion, and per-task scheduling only around the incident; avoid enlarging queue or bypassing RF bounds checks.",
            "Re-evaluate zero-cache only as a separately controlled candidate after establishing stable baseline/reproduction; one aborted ON case cannot establish either benefit or cause.",
        ],
    }


if __name__ == "__main__":
    report = {"scope":"local-only source, log, and small semantic model",
              "remote_changes":"none; authorized exact rollback already completed separately",
              "causal_status":"UE sequencing collapse identified; first trigger unresolved; no zero-cache causal attribution",
              "model_checks":model_checks(), "source_review":source_review(),
              "cases":{c:{"transport":transport(c),
                           "logs":{r:log_analysis(c,r) for r in ["gnb","ue"]}}
                       for c in ["cacheoff164","cacheon165"]}}
    (OUT / "cacheon165-abort-review.json").write_text(json.dumps(report,indent=2)+"\n", encoding="utf-8",newline="\n")
    for case, entry in report["cases"].items():
        print(case, entry["transport"]["roles"])
        print("gnb threads",entry["transport"].get("gnb_thread_deltas"))
        print("UE counts",{k:len(v) for k,v in entry["logs"]["ue"]["matching_line_numbers"].items()})
        bounds=entry["logs"]["ue"]["bounds"]
        if bounds:print("UE first/last lag ms",bounds[0]["origin_minus_timestamp_ms"], bounds[-1]["origin_minus_timestamp_ms"])
    print("MODEL_CHECKS_PASSED",len(report["model_checks"]))
