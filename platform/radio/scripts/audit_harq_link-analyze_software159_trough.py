"""Offline coarse radio-time alignment for the two observed TCP recovery events."""
from pathlib import Path
import bisect
import collections
import hashlib
import json
import re
import statistics
import sys
from correlate import read_trace,correlate

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'audit_phy_feedback'))
from parse_rate_diag import parse

case='software159';raw=ROOT/'private_snapshots/recent'/case
result=json.loads((ROOT/'evidence'/(case+'-tcp')/'result.json').read_text())
summary=json.loads((Path(__file__).parent/(case+'-summary.json')).read_text())
mac=json.loads((ROOT/'audit_phy_feedback'/(case+'-steady-mac.json')).read_text())
start=result['started_unix'];offset=summary['clock_offsets_host_ahead_seconds']
g,gs=read_trace(raw/'gnb/radio.log','gnb',offset['gnb']);u,us=read_trace(raw/'ue/radio.log','ue',offset['ue'])
links=correlate(g,u,gs+us)['links']
parsed=parse(raw/'gnb/radio.log');anchors=sorted(g,key=lambda r:r['line']);lines=[r['line'] for r in anchors]
times={}
for row in parsed['rows']:
    index=bisect.bisect_left(lines,row['line'])
    nearby=anchors[max(0,index-1):min(len(anchors),index+1)]
    a=min(nearby,key=lambda r:abs(r['line']-row['line']))
    delta_frame=((row['absolute_frame']%1024-a['f']+512)%1024)-512
    seconds=a['corrected_wall_s']-start+delta_frame*.01-a['s']*.0005
    times[row['rnti'],row['absolute_frame']]=seconds
aligned=[]
for row in mac['joined_intervals']:
    begin=times[row['rnti'],row['from_absolute_frame']];end=times[row['rnti'],row['to_absolute_frame']]
    aligned.append({**row,'start_s':begin,'end_s':end})
client=json.loads((ROOT/'evidence'/(case+'-tcp')/'client.json').read_text())
server=json.loads((ROOT/'evidence'/(case+'-tcp')/'server.json').read_text())
windows=[(490,498),(498,502),(502,510),(578,584),(584,597),(585,596),(597,600)]
out=[]
for lo,hi in windows:
    crc=[r for r in u if r['tag']==2 and lo<=r['corrected_wall_s']-start<hi]
    chain=[r for r in links if lo<=r['chain']['gnb_mac']['corrected_wall_s']-start<hi]
    rows=[r for r in aligned if lo<=(r['start_s']+r['end_s'])/2<hi]
    data=[r['sum'] for r in client['intervals'] if lo<=(r['sum']['start']+r['sum']['end'])/2<hi]
    tx=[r for r in server['intervals'] if lo<=(r['sum']['start']+r['sum']['end'])/2<hi]
    dt=sum(r['seconds']for r in rows);rb=sum(r['delta']['rlc_pdu_bytes']for r in rows)
    item={'window_seconds':[lo,hi],'sampled_crc':{'n':len(crc),'fail':sum(r['crc']==0 for r in crc)},
          'harq_classes':dict(collections.Counter(r['classification']for r in chain)),
          'receiver_mbps':sum(r['bytes']for r in data)*8/sum(r['seconds']for r in data)/1e6,
          'tcp_retransmits':sum(s.get('retransmits',0)for r in tx for s in r['streams']),
          'sender_cwnd_min_max':[min(s['snd_cwnd']for r in tx for s in r['streams']),max(s['snd_cwnd']for r in tx for s in r['streams'])],
          'sender_rtt_us_first_last':[tx[0]['streams'][0]['rtt'],tx[-1]['streams'][0]['rtt']],
          'mac_radio_seconds':dt,'mac_rlc_mbps':rb*8/dt/1e6 if dt else None,
          'mac_new_pdsch_per_s':sum(r['delta']['new_pdsch']for r in rows)/dt if dt else None,
          'mac_dtx_delta':sum(r.get('dtx_delta',0)for r in rows),
          'mac_harq_abort_delta':sum(r.get('error_delta',0)for r in rows),
          'mac_pending_zero_intervals':sum(r['pending_cached_bytes']==0 for r in rows),
          'mac_interval_count':len(rows),'mac_mcs_min_max':[min(r['mcs']for r in rows),max(r['mcs']for r in rows)] if rows else None,
          'mac_rows':[{'start_s':round(r['start_s'],3),'end_s':round(r['end_s'],3),
                       **{k:r[k]for k in ['rlc_pdu_mbps','new_pdsch_per_s','pending_cached_bytes','mcs','dtx_delta','error_delta']}}for r in rows]}
    out.append(item)
special=[]
for row in links:
    if row['classification']!='ue_gnb_pucch_configuration_mismatch':continue
    chain=row['chain'];config=chain['ue_config'];phy=chain['gnb_phy']
    special.append({'seconds':chain['gnb_mac']['corrected_wall_s']-start,'key':row['key'],
                    'different_fields':{k:[config[k],phy[k]]for k in ['n_harq','prb','symbol','initial_cs','format']if config[k]!=phy[k]},
                    'ue_crc':chain['ue_crc']['crc'],'gnb_conf':phy['conf'],'gnb_snr10':phy['snr10'],
                    'interpretation':'One1-bit vs2-bit codebook observation; lost DCI is possible. It does not prove wrong scheduler/codebook software or explain all stalls.'})
report={'case':case,'windows':out,'configuration_mismatch_examples':special,
        'limitations':['MAC row time uses nearest asynchronously emitted gNB HARQ record plus exact NR frame/slot difference. Boundaries are approximate; statistics cover1.28s radio intervals.',
                       'Sampled CRC/HARQ is deterministic stride31; sparse success cannot exclude unsampled transient radio errors.',
                       'RLC-rate includes retransmission/control bytes. Cached pending0 is not proof that no unacknowledged RLC SDUs remain.',
                       'The identical0.26Mbps slow-tail pattern is consistent with the independent45ms RLC poll mechanism, but no live wait-list/STATUS SN trace was collected.'],
        'source_hashes':summary['provenance']['logs'],'analysis_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
target=Path(__file__).parent/'software159-trough-compact.json';target.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
print(json.dumps({'output':str(target),'windows':[{k:v for k,v in r.items()if k!='mac_rows'}for r in out],'configuration_mismatch':special},indent=2))
