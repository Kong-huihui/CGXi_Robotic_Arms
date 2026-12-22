"""Bounded local snapshot of growing BBR observer data; no remote actions."""
from pathlib import Path
import collections,hashlib,json,math,statistics,time
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).resolve().parent
def quantiles(values):
    x=sorted(values)
    def at(p):
        q=(len(x)-1)*p;i=int(q);return x[i]+(x[min(i+1,len(x)-1)]-x[i])*(q-i)
    return dict(zip(('min','p10','median','p90','max'),(at(p) for p in (0,.1,.5,.9,1)))) if x else None
def summarize(case):
    path=ROOT/'private_snapshots'/(case+'_tcp_bbr_observer.jsonl')
    with path.open('rb') as f:raw=f.read()
    records=[];incomplete=0
    for line in raw.splitlines():
        try:records.append(json.loads(line))
        except ValueError:incomplete+=1
    data=[]
    for r in records:
        for t in r.get('tcp_info',[]):
            if t.get('congestion')=='bbr' and t.get('bytes_sent',0)>1000000:data.append((r,t))
    identities={(t['pid'],t['start_ticks'],t['inode']) for r,t in data};assert len(identities)==1
    first_r,first=data[0];last_r,last=data[-1];dt=last_r['unix']-first_r['unix']
    values=collections.defaultdict(list);intervals=[]
    for i,(r,t) in enumerate(data):
        cc=t['cc_info'];cwnd=t['cwnd_bytes'];rtt=t['rtt_us']/1e6
        scalars={'rtt_ms':t['rtt_us']/1000,'cwnd_bytes':cwnd,'unacked_segments':t['unacked'],
                 'inflight_to_cwnd':t['inflight_segments_proxy']/t['snd_cwnd'],
                 'notsent_MB':t['notsent_bytes']/1e6,'receiver_window_MB':t['snd_wnd']/1e6,
                 'delivery_estimate_Mbps':t['delivery_rate_Bps']*8/1e6,'pacing_Mbps':t['pacing_rate_Bps']*8/1e6,
                 'BBR_bandwidth_Mbps':cc['bandwidth_Bps']*8/1e6,'BBR_min_rtt_ms':cc['min_rtt_us']/1000,
                 'cwnd_over_RTT_Mbps':cwnd*8/rtt/1e6,'RTT_over_BBR_min':t['rtt_us']/max(cc['min_rtt_us'],1)}
        for k,v in scalars.items():values[k].append(v)
        if i:
            prev_r,prev=data[i-1];delta=r['unix']-prev_r['unix'];assert delta>0 and t['bytes_acked']>=prev['bytes_acked']
            intervals.append({'elapsed_s':r['elapsed_s'],'seconds':delta,'ack_Mbps':(t['bytes_acked']-prev['bytes_acked'])*8/delta/1e6,
                'retrans_delta':t['total_retrans']-prev['total_retrans'],'rtt_ms':scalars['rtt_ms'],
                'cwnd':t['snd_cwnd'],'pacing_Mbps':scalars['pacing_Mbps'],'bw_Mbps':scalars['BBR_bandwidth_Mbps']})
    windows=[]
    for begin in range(0,math.ceil((last_r['elapsed_s']-first_r['elapsed_s'])/60)):
        subset=[(r,t) for r,t in data if begin*60<=r['elapsed_s']-first_r['elapsed_s']<(begin+1)*60]
        if len(subset)<2:continue
        a,x=subset[0];b,y=subset[-1];seconds=b['unix']-a['unix']
        windows.append({'start_observer_s':a['elapsed_s'],'end_observer_s':b['elapsed_s'],
                        'ack_Mbps':(y['bytes_acked']-x['bytes_acked'])*8/seconds/1e6,'retrans_delta':y['total_retrans']-x['total_retrans'],
                        'rtt_median_ms':statistics.median(t['rtt_us']/1000 for _,t in subset)})
    result={'case':case,'data_samples':len(data),'ended':any(r.get('event')=='after' for r in records),'incomplete_json_lines':incomplete,
            'snapshot_bytes':len(raw),'snapshot_sha256':hashlib.sha256(raw).hexdigest(),'first_last_unix':[first_r['unix'],last_r['unix']],
            'observer_elapsed_seconds':[first_r['elapsed_s'],last_r['elapsed_s']],
            'TCP_busy_age_first_s':first['busy_time_us']/1e6,'identity_count':len(identities),
            'ACK_progress_Mbps':(last['bytes_acked']-first['bytes_acked'])*8/dt/1e6,
            'counter_delta':{k:last[k]-first[k] for k in ('bytes_acked','total_retrans','bytes_retrans','rwnd_limited_us','sndbuf_limited_us','busy_time_us')},
            'quantiles':{k:quantiles(v) for k,v in values.items()},
            'percentages':{'app_limited':100*sum(t['delivery_rate_app_limited'] for r,t in data)/len(data),
                           'notsent_above_1MB':100*sum(t['notsent_bytes']>1000000 for r,t in data)/len(data),
                           'inflight_at_least_90pct_cwnd':100*sum(t['inflight_segments_proxy']>=.9*t['snd_cwnd'] for r,t in data)/len(data)},
            'phase_counts':dict(collections.Counter(t['cc_info']['phase_proxy'] for r,t in data)),
            'one_second_ack_quantiles':quantiles([x['ack_Mbps'] for x in intervals]),
            'below_5Mbps_intervals':[x for x in intervals if x['ack_Mbps']<5],
            'windows_60s':windows}
    return result
if __name__=='__main__':
    results={name:summarize(name) for name in ('long170','long202')}
    report={'scope':'local-only growing-file snapshot; no network or RF','created_unix':time.time(),'cases':results,
      'interpretation':[
       'Queued notsent bytes plus non-app-limited and zero sndbuf/rwnd-limited counters mean application supply/receiver window are not limiting. Low MAC pending can still result from sender pacing/cwnd gating upstream of the core.',
       'ACK progress, BBR bandwidth estimate and cwnd/RTT relationships describe the existing equilibrium; they do not establish whether it originated in radio loss, PDCP HOL, ACK aggregation or BBR startup.',
       'Current long202 observer begins after roughly262s of TCP busy time, so it does not cover initial startup or the three recovery probes.',
       'Compare a fresh connection under the same radio process/config before treating old BBR bandwidth as a physical capacity limit. No live congestion-control or sysctl change is justified by this snapshot alone.',
       '1Hz sampled inflight/cwnd can alias bursts. Exported gains infer phase and are not direct kernel mode fields. bytes_acked is not receiver iperf goodput.']}
    output=HERE/'long202-vs-long170-bbr-partial.json';output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:{'samples':v['data_samples'],'ACK_Mbps':v['ACK_progress_Mbps'],'q':v['quantiles'],'percentages':v['percentages'],'deltas':v['counter_delta'],'phases':v['phase_counts']} for k,v in results.items()},indent=2))
