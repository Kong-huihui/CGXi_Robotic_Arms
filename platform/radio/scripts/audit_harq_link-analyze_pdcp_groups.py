"""Local bounded PDCP discard grouping; approximate log-time alignment only."""
import bisect
import collections
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path
from correlate import read_trace

ROOT = Path(__file__).resolve().parents[1]


def analyze(case):
    root = ROOT / "private_snapshots/recent" / case
    log = root / "ue/radio.log"
    summary = json.loads((Path(__file__).parent / (case + "-summary.json")).read_text())
    result = json.loads((ROOT / "evidence" / (case + "-tcp") / "result.json").read_text())
    server = json.loads((ROOT / "evidence" / (case + "-tcp") / "server.json").read_text())
    start = result["started_unix"]
    traces, _ = read_trace(log, "ue", summary["clock_offsets_host_ahead_seconds"]["ue"])
    traces.sort(key=lambda r:r["line"])
    trace_lines = [r["line"] for r in traces]
    groups = collections.defaultdict(list)
    for i,line in enumerate(log.read_text(encoding="utf-8", errors="replace").splitlines(),1):
        m = re.search(r"discard NR PDU rcvd_count=(\d+), entity->rx_deliv (\d+),sdu_in_list (\d+)",line)
        if not m:
            continue
        count,deliv,inlist = map(int,m.groups())
        if count >= deliv or inlist:
            continue
        p = bisect.bisect_left(trace_lines,i)
        near = traces[max(0,p-1):min(len(traces),p+1)]
        t = statistics.mean(r["corrected_wall_s"] for r in near)-start
        groups[deliv].append({"count":count,"line":i,"time_approx_s":t})
    output = []
    for deliv, rows in groups.items():
        tmin = min(r["time_approx_s"] for r in rows)
        tmax = max(r["time_approx_s"] for r in rows)
        tcp = [r["streams"][0] for r in server["intervals"]
               if tmin-1 <= (r["sum"]["start"]+r["sum"]["end"])/2 <= tmax+2]
        output.append({"rx_deliv":deliv,"records":len(rows),"unique_counts":len({r['count']for r in rows}),
                       "count_range":[min(r["count"]for r in rows),max(r["count"]for r in rows)],
                       "line_range":[min(r["line"]for r in rows),max(r["line"]for r in rows)],
                       "time_approx_s":[tmin,tmax],
                       "nearby_TCP_intervals":[{"start_s":r["start"],"retx":r.get("retransmits",0),
                                                "rtt_us":r["rtt"],"cwnd_bytes":r["snd_cwnd"]}for r in tcp]})
    report = {"case":case,"total_late_records":sum(len(x)for x in groups.values()),
              "rx_deliv_groups":len(groups),"groups":sorted(output,key=lambda r:r["time_approx_s"]),
              "log_sha256":hashlib.sha256(log.read_bytes()).hexdigest(),
              "limitations":["Nearest emitted HARQ trace gives only coarse alignment; trace collectors are asynchronous.",
                             "A received COUNT below rx_deliv proves it was rejected as old, not the original missing packet's age or exact timer-start/expiry.",
                             "Nearby TCP retransmission intervals can overlap multiple groups and must not be summed as causal packet mappings."]}
    target=Path(__file__).parent/(case+"-pdcp-groups.json")
    target.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"case":case,"total":report["total_late_records"],"groups":len(groups),
                      "largest":sorted(output,key=lambda r:r["records"],reverse=True)[:5]},indent=2))


if __name__ == "__main__":
    for case in sys.argv[1:]:
        analyze(case)
