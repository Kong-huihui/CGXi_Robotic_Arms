"""Local crash chronology; incomplete TCP is never presented as a valid long trial."""
import bisect
import collections
import hashlib
import json
import statistics
import sys
from pathlib import Path
from correlate import read_trace, correlate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "audit_phy_feedback"))
from parse_rate_diag import parse


def analyze(name):
    raw = ROOT / "private_snapshots/recent" / name
    result = json.loads((ROOT / "evidence" / (name + "-tcp") / "result.json").read_text())
    client = json.loads((ROOT / "evidence" / (name + "-tcp") / "client.json").read_text())
    summary = json.loads((Path(__file__).parent / (name + "-summary.json")).read_text())
    mac = json.loads((ROOT / "audit_phy_feedback" / (name + "-steady-mac.json")).read_text())
    offsets = summary["clock_offsets_host_ahead_seconds"]
    start = result["started_unix"]
    g, gs = read_trace(raw / "gnb/radio.log", "gnb", offsets["gnb"])
    u, us = read_trace(raw / "ue/radio.log", "ue", offsets["ue"])
    links = correlate(g, u, gs + us)["links"]
    for r in g + u:
        r["t"] = r["corrected_wall_s"] - start
    parsed = parse(raw / "gnb/radio.log")
    # Infer one unwrapped frame origin from actual trace anchors. Extrapolating
    # each later MAC row modulo1024 from the final trace would alias post-crash
    # intervals every10.24s into the collapse window.
    macrows = sorted(parsed["rows"], key=lambda r:r["line"])
    lines = [r["line"] for r in macrows]
    origins = []
    for a in g:
        i = bisect.bisect_left(lines, a["line"])
        row = min(macrows[max(0,i-1):min(len(macrows),i+1)], key=lambda r:abs(r["line"]-a["line"]))
        absolute = row["absolute_frame"] + ((a["f"]-row["absolute_frame"]%1024+512)%1024)-512
        origins.append(a["t"]-absolute*.01-a["s"]*.0005)
    origin = statistics.median(origins)
    times = {(r["rnti"], r["absolute_frame"]):origin+r["absolute_frame"]*.01 for r in macrows}
    intervals = []
    for r in mac["joined_intervals"]:
        intervals.append({**r, "start_s": times[r["rnti"], r["from_absolute_frame"]],
                          "end_s": times[r["rnti"], r["to_absolute_frame"]]})
    windows = [(0,20), (20,40), (40,60), (60,80), (80,82), (82,84), (84,90), (90,100)]
    blocks = []
    for lo, hi in windows:
        rx = [r["sum"] for r in client["intervals"] if lo <= (r["sum"]["start"]+r["sum"]["end"])/2 < hi]
        crcs = [r for r in u if r["tag"] == 2 and r["rv"] == 0 and lo <= r["t"] < hi]
        chain = [r for r in links if lo <= r["chain"]["gnb_mac"]["t"] < hi]
        rows = [r for r in intervals if lo <= (r["start_s"]+r["end_s"])/2 < hi]
        sec = sum(r["seconds"] for r in rows)
        new = sum(r["delta"]["new_pdsch"] for r in rows)
        delays = [(r["chain"]["ue_gen"]["mono_ns"]-r["chain"]["ue_config"]["mono_ns"])/1000
                  for r in chain if "ue_gen" in r["chain"] and "ue_config" in r["chain"]]
        blocks.append({
            "window_s": [lo, hi],
            "tcp_receiver_mbps": sum(r["bytes"] for r in rx)*8/sum(r["seconds"] for r in rx)/1e6 if rx else None,
            "mcs19_rv0_crc": {"n": sum(r["mcs"] == 19 for r in crcs),
                              "fail": sum(r["mcs"] == 19 and r["crc"] == 0 for r in crcs)},
            "harq_classes": dict(collections.Counter(r["classification"] for r in chain)),
            "config_to_gen_us": {"n": len(delays), "median": statistics.median(delays) if delays else None,
                                 "max": max(delays) if delays else None},
            "mac_seconds": sec, "mac_intervals": len(rows),
            "mac_rlc_mbps": sum(r["delta"]["rlc_pdu_bytes"] for r in rows)*8/sec/1e6 if sec else None,
            "mac_new_pdsch_per_s": new/sec if sec else None,
            "mac_avg_new_prb": sum(r["delta"]["new_rb"] for r in rows)/new if new else None,
            "mac_dtx": sum(r["dtx_delta"] for r in rows),
            "mac_aborts": sum(r["error_delta"] for r in rows),
        })
    last = {str(tag): {k: r[k] for k in ("line", "f", "s", "t", "mono_ns")}
            for tag in range(1, 6) if (matches := [r for r in u if r["tag"] == tag])
            for r in [max(matches, key=lambda x: x["mono_ns"]) ]}
    errors = {}
    for role in ["gnb", "ue"]:
        text = (raw / role / "radio.log").read_text(encoding="utf-8", errors="replace").splitlines()
        patterns = ["Failed to write to RF", "Error in ul config consistency", "no active cw",
                    "invalid parameters", "Problem in rate_matching", "Write queue full",
                    "Assertion", "SN error", "txaddr_offset", "PBCH decoding not successful"]
        errors[role] = {}
        for pattern in patterns:
            hits = [(i+1, x) for i,x in enumerate(text) if pattern in x]
            errors[role][pattern] = {"count": len(hits), "first": hits[0] if hits else None,
                                    "last": hits[-1] if hits else None}
    near = [{k: r.get(k) for k in ["t", "tag", "f", "s", "dl_f", "dl_s", "mcs", "crc", "tbs_bits", "segments", "done_segments", "ready", "ack"]}
            for r in sorted(u, key=lambda x:x["mono_ns"])[-14:]]
    return {"case": name, "full_window": result["full_window"],
            "receiver_reported_mbps": result["receiver_mbps"],
            "receiver_reported_duration": result["receiver"]["seconds"],
            "ue_session": json.loads((raw/"ue/session.json").read_text()),
            "blocks": blocks, "last_trace_by_tag": last,
            "harq_counts": summary["counts"], "errors": errors,
            "last_trace_bounded_examples": near,
            "source_sha256": summary["provenance"]["logs"],
            "collector_accounting": summary.get("collector_accounting", {}),
            "mac_frame_clock_origin_seconds": origin,
            "trace_frame_clock_origin_residual_range_seconds": [min(origins)-origin, max(origins)-origin],
            "last_mac_intervals": [{k:r[k] for k in ["start_s", "end_s", "mcs", "bler", "dtx_delta", "error_delta"] if k in r} for r in intervals[-10:]],
            "limitations": ["Aborted165 has no valid sender JSON/end; receiver47.657Mbps spans194.894s timeout and is not a completed180s test.",
                            "AfterUE exits, no UEafter telemetry/thread snapshot exists; no activeport drop delta can be computed.",
                            "Trace producers timestamp events before asynchronous collectors output. Plain error line order is not exact event order.",
                            "MAC intervals are coarsely aligned from NRframe and nearbytrace; SFN31 sampling can miss a fast transition.",
                            "Very good CRC until lastsample excludes prolonged observed decoding deterioration, not a final short waveform/timing corruption."]}


if __name__ == "__main__":
    report = {n: analyze(n) for n in ["cacheoff164", "cacheon165"]}
    out = Path(__file__).parent / "cacheon165-abort-compact.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({n: {k:v[k] for k in ["full_window", "blocks", "last_trace_by_tag"]} for n,v in report.items()}, indent=2))
