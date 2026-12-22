"""Local bounded temporal summaries for cache OFF/ON; no full-link dump."""
from pathlib import Path
import argparse
import bisect
import collections
import hashlib
import json
import statistics
import sys
from correlate import read_trace,correlate

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'audit_phy_feedback'))
from parse_rate_diag import parse


def analyze(case,step):
    raw=ROOT/'private_snapshots/recent'/case
    result=json.loads((ROOT/'evidence'/(case+'-tcp')/'result.json').read_text())
    summary=json.loads((Path(__file__).parent/(case+'-summary.json')).read_text())
    compact=json.loads((Path(__file__).parent/(case+'-compact-metrics.json')).read_text())
    mac=json.loads((ROOT/'audit_phy_feedback'/(case+'-steady-mac.json')).read_text())
    offset=summary['clock_offsets_host_ahead_seconds'];start=result['started_unix'];duration=result['requested_seconds']
    g,gs=read_trace(raw/'gnb/radio.log','gnb',offset['gnb']);u,us=read_trace(raw/'ue/radio.log','ue',offset['ue'])
    links=correlate(g,u,gs+us)['links'];parsed=parse(raw/'gnb/radio.log')
    anchors=sorted(g,key=lambda r:r['line']);lines=[r['line']for r in anchors];times={}
    for row in parsed['rows']:
        i=bisect.bisect_left(lines,row['line']);a=min(anchors[max(0,i-1):min(len(anchors),i+1)],key=lambda x:abs(x['line']-row['line']))
        delta=((row['absolute_frame']%1024-a['f']+512)%1024)-512
        times[row['rnti'],row['absolute_frame']]=a['corrected_wall_s']-start+delta*.01-a['s']*.0005
    intervals=[]
    for r in mac['joined_intervals']:
        end=times[r['rnti'],r['to_absolute_frame']];begin=times[r['rnti'],r['from_absolute_frame']]
        intervals.append({**r,'start_s':begin,'end_s':end})
    client=json.loads((ROOT/'evidence'/(case+'-tcp')/'client.json').read_text())
    server=json.loads((ROOT/'evidence'/(case+'-tcp')/'server.json').read_text())
    blocks=[]
    for lo in range(0,duration,step):
        hi=min(lo+step,duration)
        rx=[r['sum']for r in client['intervals']if lo<=(r['sum']['start']+r['sum']['end'])/2<hi]
        tx=[r['streams'][0]for r in server['intervals']if lo<=(r['sum']['start']+r['sum']['end'])/2<hi]
        rows=[r for r in intervals if lo<=(r['start_s']+r['end_s'])/2<hi]
        crcs=[r for r in u if r['tag']==2 and r['rv']==0 and lo<=r['corrected_wall_s']-start<hi]
        trace=[r for r in links if lo<=r['chain']['gnb_mac']['corrected_wall_s']-start<hi]
        sec=sum(r['seconds']for r in rows);new=sum(r['delta']['new_pdsch']for r in rows)
        blocks.append({'window_s':[lo,hi],'tcp_receiver_mbps':sum(r['bytes']for r in rx)*8/sum(r['seconds']for r in rx)/1e6,
                       'tcp_retransmits':sum(r.get('retransmits',0)for r in tx),'tcp_rtt_us_median':statistics.median(r['rtt']for r in tx),
                       'tcp_cwnd_bytes_median':statistics.median(r['snd_cwnd']for r in tx),
                       'mcs19_crc_n':sum(r['mcs']==19 for r in crcs),'mcs19_crc_fail':sum(r['mcs']==19 and r['crc']==0 for r in crcs),
                       'harq_classes':dict(collections.Counter(r['classification']for r in trace)),
                       'mac_seconds':sec,'mac_rlc_mbps':sum(r['delta']['rlc_pdu_bytes']for r in rows)*8/sec/1e6,
                       'mac_new_pdsch_per_s':new/sec,'mac_avg_new_prb':sum(r['delta']['new_rb']for r in rows)/new if new else None,
                       'mac_pending_zero_intervals':sum(r['pending_cached_bytes']==0 for r in rows),'mac_interval_count':len(rows),
                       'mac_dtx':sum(r['dtx_delta']for r in rows),'mac_harq_aborts':sum(r['error_delta']for r in rows)})
    small=[{'start':r['sum']['start'],'seconds':r['sum']['seconds'],'cwnd':r['streams'][0]['snd_cwnd'],
            'rtt_us':r['streams'][0]['rtt'],'bytes':r['streams'][0]['bytes'],'retransmits':r['streams'][0].get('retransmits',0)}
            for r in server['intervals']if r['streams'][0]['snd_cwnd']<=5792]
    out={'case':case,'receiver_mbps':result['receiver_mbps'],'blocks':blocks,'cwnd_at_most4MSS_samples':small,
         'transport':compact['transport_deltas'],'pdcp_late':compact['pdcp_late_records'],
         'collector_reported_drop_or_io_error':any(x['any_reported_drop_or_io_error']for x in compact['collector_accounting'].values()),
         'collector_status_tail_offsets':{k:x['parsed_records']-x['last_accepted']for k,x in compact['collector_accounting'].items()},
         'matched_fulltb_phase':[r for r in compact['mcs_tbs_phase_rv0']if r['mcs']==19 and r['tbs_bits']==118896],
         'limitations':['HARQ samples are deterministic SFN%31. MAC1.28s windows are coarsely aligned by radio frame and nearest emitted trace record.',
                        'Zero cached RLC pending does not count all outstanding RLC retransmissions. Packet drops and timing can vary between runs; OFF/ON throughput is not by itself a causal proof.',
                        'Positive parsed-minus-last-status offsets can be final events after the last periodic status, not lost collector events.'],
         'source_hashes':summary['provenance']['logs'],'analysis_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    target=Path(__file__).parent/(case+'-temporal-compact.json');target.write_text(json.dumps(out,indent=2)+'\n',encoding='utf8')
    return out


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('case');p.add_argument('--step',type=int,default=20);a=p.parse_args()
    r=analyze(a.case,a.step)
    print(json.dumps({k:r[k]for k in ['case','receiver_mbps','blocks','cwnd_at_most4MSS_samples']},indent=2))
