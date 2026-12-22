"""Summarize a local private observer file; no remote connection or mutation."""
import argparse
import collections
import json
from pathlib import Path
import re
import statistics

def analyze(path):
    rows=[];incomplete=0
    for line in path.read_text().splitlines():
        try:rows.append(json.loads(line))
        except ValueError:incomplete+=1
    data=[(r,t) for r in rows for t in r.get('tcp_info',[]) if t.get('bytes_sent',0)>1000000]
    if not data:return {'data_samples':0,'incomplete_json_lines':incomplete}
    phase=lambda t:t.get('cc_info',{}).get('phase_proxy','unavailable')
    runs=[];current=[]
    for r,t in data:
        if phase(t)=='PROBE_RTT_candidate':
            current.append({'elapsed_s':r['elapsed_s'],'cwnd':t['snd_cwnd'],'inflight_proxy':t['inflight_segments_proxy'],
                            'rtt_us':t['rtt_us'],'bytes_acked':t['bytes_acked'],'total_retrans':t['total_retrans'],
                            'snd_wnd':t['snd_wnd'],'pacing_gain':t['cc_info']['pacing_gain_raw'],'cwnd_gain':t['cc_info']['cwnd_gain_raw']})
        elif current:runs.append(current);current=[]
    if current:runs.append(current)
    first_r,first=data[0];last_r,last=data[-1]
    elapsed=last_r['elapsed_s']-first_r['elapsed_s']
    keys=['snd_cwnd','rtt_us','inflight_segments_proxy','snd_wnd','backoff','probes','rwnd_limited_us','sndbuf_limited_us','total_retrans']
    return {'data_samples':len(data),'elapsed_first_last_s':[first_r['elapsed_s'],last_r['elapsed_s']],
            'identity_count':len({(t['pid'],t['start_ticks'],t['inode']) for r,t in data}),
            'phase_counts':dict(collections.Counter(phase(t) for r,t in data)),
            'ranges':{k:[min(t[k] for r,t in data),max(t[k] for r,t in data)] for k in keys},
            'acknowledged_rate_mbps_between_samples':(last['bytes_acked']-first['bytes_acked'])*8/elapsed/1e6 if elapsed else None,
            'probe_rtt_sample_runs':runs,'max_consecutive_probe_rtt_samples':max(map(len,runs),default=0),
            'rtt_over_200ms':[{'elapsed_s':r['elapsed_s'],'rtt_us':t['rtt_us'],'cwnd':t['snd_cwnd'],'phase':phase(t),'total_retrans':t['total_retrans']} for r,t in data if t['rtt_us']>200000],
            'last':{'elapsed_s':last_r['elapsed_s'],'phase':phase(last),'cwnd':last['snd_cwnd'],'rtt_us':last['rtt_us'],
                    'bytes_acked':last['bytes_acked'],'total_retrans':last['total_retrans'],'inflight':last['inflight_segments_proxy'],
                    'cc_info':last['cc_info']},
            'sample_cost_median_ms':statistics.median(r['sample_cost_ms'] for r,t in data),
            'observer_process_cpu_total_ms':last_r.get('observer_total_cpu_ms'),
            'ended':any(r.get('event')=='after' for r in rows),'incomplete_json_lines':incomplete,
            'limits':['1Hz samples bound observed consecutive states, not exact mode durations.','BBR mode is inferred from exported gain pairs; not directly exported.','bytes_acked delta is sender ACK progress, not a replacement for receiver iperf goodput.','Observer CPU excludes child ss cost.','RLC mode initialization gate is configuration evidence; no per-timeout SN execution trace is present.']}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('case');p.add_argument('--save',action='store_true');a=p.parse_args()
    if not re.fullmatch('[A-Za-z0-9_-]+',a.case):raise SystemExit('Invalid case')
    root=Path(__file__).resolve().parents[1]
    result=analyze(root/'private_snapshots'/(a.case+'_tcp_bbr_observer.jsonl'))
    result['case']=a.case
    if a.save:(Path(__file__).parent/(a.case+'-tcp-bbr-analysis.json')).write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))
