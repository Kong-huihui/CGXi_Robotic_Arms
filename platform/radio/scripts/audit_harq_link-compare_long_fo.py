"""Compact local time/phase comparison; does not save full linked HARQ records."""
from pathlib import Path
import argparse
import bisect
import collections
import hashlib
import json
import re
from correlate import read_trace, correlate

ROOT=Path(__file__).resolve().parents[1]


def analyze(case):
    raw=ROOT/'private_snapshots/recent'/case
    metrics=json.loads((Path(__file__).parent/(case+'-compact-metrics.json')).read_text())
    result=json.loads((ROOT/'evidence'/(case+'-tcp')/'result.json').read_text())
    summary=json.loads((Path(__file__).parent/(case+'-summary.json')).read_text())
    started=result['started_unix'];duration=result['requested_seconds']
    offsets=summary['clock_offsets_host_ahead_seconds']
    g,gs=read_trace(raw/'gnb/radio.log','gnb',offsets['gnb'])
    u,us=read_trace(raw/'ue/radio.log','ue',offsets['ue'])
    linked=correlate(g,u,gs+us)
    bins={i:collections.Counter() for i in range((duration+59)//60)}
    phases=collections.defaultdict(collections.Counter)
    earlylate=collections.defaultdict(collections.Counter)
    mcs19_index=0
    for row in u:
        if row['tag']!=2 or row['rv']!=0:continue
        seconds=row['corrected_wall_s']-started
        if not 0<=seconds<duration:continue
        bucket=int(seconds//60);b=bins[bucket]
        b['rv0_n']+=1;b['rv0_fail']+=row['crc']==0
        if row['mcs']!=19:continue
        b['mcs19_n']+=1;b['mcs19_fail']+=row['crc']==0
        region='first5000_mcs19' if mcs19_index<5000 else 'remaining_mcs19'
        earlylate[region]['n']+=1;earlylate[region]['crc_fail']+=row['crc']==0
        mcs19_index+=1
        if row['tbs_bits']!=118896:continue
        phase='odd_slot0' if row['dl_s']==0 and row['dl_f']%2 else 'even_slot0' if row['dl_s']==0 else 'slot10' if row['dl_s']==10 else 'other'
        phases[(bucket,phase)]['n']+=1;phases[(bucket,phase)]['crc_fail']+=row['crc']==0
        b['matched_tbs_n']+=1;b['matched_tbs_fail']+=row['crc']==0
    for link in linked['links']:
        row=link['chain']['gnb_mac']
        seconds=row['corrected_wall_s']-started
        if 0<=seconds<duration:bins[int(seconds//60)][link['classification']]+=1
    # PDCP warnings lack timestamps. Use nearest surrounding UE diagnostic line
    # only for coarse 60s bins; collector flushing can reorder around boundaries.
    anchors=sorted((r['line'],r['corrected_wall_s']) for r in u)
    positions=[x[0] for x in anchors]
    for line_no,line in enumerate((raw/'ue/radio.log').read_text(encoding='utf8',errors='replace').splitlines(),1):
        match=re.search(r'discard NR PDU rcvd_count=(\d+), entity->rx_deliv (\d+),sdu_in_list (\d+)',line)
        if not match or not(int(match[1])<int(match[2]) and match[3]=='0'):continue
        pos=bisect.bisect_left(positions,line_no)
        neighbors=anchors[max(0,pos-1):min(len(anchors),pos+1)]
        if not neighbors:continue
        seconds=min(neighbors,key=lambda x:abs(x[0]-line_no))[1]-started
        if 0<=seconds<duration:bins[int(seconds//60)]['pdcp_late_approx']+=1
    client=json.loads((ROOT/'evidence'/(case+'-tcp')/'client.json').read_text())
    server=json.loads((ROOT/'evidence'/(case+'-tcp')/'server.json').read_text())
    for role,data in [('receiver',client),('sender',server)]:
        for item in data['intervals']:
            s=item['sum'];mid=(s['start']+s['end'])/2
            if not 0<=mid<duration:continue
            b=bins[int(mid//60)]
            b[role+'_bytes']+=s['bytes'];b[role+'_seconds']+=s['seconds']
            if role=='sender':b['tcp_retransmits']+=sum(x.get('retransmits',0) for x in item['streams'])
    for b in bins.values():
        if b['receiver_seconds']:b['receiver_mbps']=b['receiver_bytes']*8/b['receiver_seconds']/1e6
        if b['mcs19_n']:b['mcs19_crc_failure_fraction']=b['mcs19_fail']/b['mcs19_n']
    manifests={r:json.loads((raw/r/'manifest.json').read_text()) for r in ('gnb','ue')}
    return {
        'case':case,'receiver_mbps':result['receiver_mbps'],'duration_s':duration,
        'mcs19_5000_sample_windows':dict(earlylate),
        'sixty_second_bins':[{'start_s':i*60,**dict(b)} for i,b in bins.items()],
        'matched_mcs19_rv0_tbs118896_by_bin':[{'start_s':b*60,'phase':p,**dict(c)} for (b,p),c in sorted(phases.items())],
        'all_session_matched_phase':[x for x in metrics['mcs_tbs_phase_rv0'] if x['mcs']==19 and x['tbs_bits']==118896],
        'all_session_harq_counts':metrics['harq_chain_counts'],'steady_mac':metrics['steady_mac'],
        'pdcp_late_records':metrics['pdcp_late_records'],'tcp_retransmits':metrics['tcp_retransmits'],
        'transport_deltas':metrics['transport_deltas'],
        'collector_all_zero_reported_drops':all(not x['any_reported_drop_or_io_error'] for x in metrics['collector_accounting'].values()),
        'config':{'ue_env':{k:v for k,v in manifests['ue']['env'].items() if any(s in k for s in ['SHIFT','FO','RELIABLE','CONTROL','ALIGNED'])},
                  'ue_software_fo_argv':'--cont-fo-comp' in manifests['ue']['command'],
                  'mapped_critical_hashes':{r:{Path(k).name:v for k,v in m['mapped_libraries'].items() if Path(k).name in ['nr-softmodem','nr-uesoftmodem','libldpc.so','libdpdkrf.so','liboai_dpdkrfdevif.so']} for r,m in manifests.items()}},
        'provenance':metrics['provenance']}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('cases',nargs='+');a=p.parse_args()
    out={'cases':[analyze(case) for case in a.cases],
         'interpretation':[
             'These are observed decoding/feedback differences, not a single-factor causal estimate of software FO.',
             '148 uses initial RX shift2 then post1 and hardware retune;158 uses fixed1 and continuous software FO. Default-OFF lower/LDPC binaries also differ and measured host RX drops differ.',
             'Earlier hardware-FO153 had only2/2292 sampled MCS19 CRC failures and fixed-RX1 hardware155 had3/1498; low CRC can occur without software FO.',
             'Deterministic feedback SFN%31 sampling supplies repeated time/slot coverage but does not make samples independent or provide a full-session BLER estimator.',
             'A matched TBS controls coding size, not fading, residual CFO, RX timing or host scheduling. Odd-slot0 remains a relative hotspot if its residual failure fraction is higher.',
             'Minute bins use calibrated event wall time relative to client invocation; PDCP bins use nearby asynchronous diagnostic lines and are approximate at boundaries.',
             'MAC steady statistics exclude first5active seconds and inactive intervals; total TCP acceptance uses complete receiver window instead.',
             'Unmatched trace chains remain incomplete, not presumed missed ACKs. No CRC/HARQ semantics are changed.'
         ],'analysis_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    dest=Path(__file__).parent/('-vs-'.join(a.cases)+'-compact-comparison.json')
    dest.write_text(json.dumps(out,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'output':str(dest),'cases':[{'case':x['case'],'receiver_mbps':x['receiver_mbps'],
            'first5000':x['mcs19_5000_sample_windows'],'minute_crc':[{'s':b['start_s'],'n':b['mcs19_n'],'fail':b['mcs19_fail']}for b in x['sixty_second_bins']]} for x in out['cases']]}))
