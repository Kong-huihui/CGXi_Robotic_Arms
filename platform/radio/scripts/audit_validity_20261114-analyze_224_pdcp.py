"""Local COUNT grouping with explicit age-unobservable boundaries; no RF."""
from pathlib import Path
import bisect,collections,hashlib,json,re,statistics,sys
R=Path(__file__).resolve().parents[1];sys.path.insert(0,str(R/'audit_harq_link'))
from correlate import read_trace

case='cap18224';raw=R/'private_snapshots/recent'/case
result=json.loads((R/'evidence'/f'{case}-tcp/result.json').read_text())
control=json.loads((R/'evidence'/f'{case}-control/outcome.json').read_text())
server=json.loads((R/'evidence'/f'{case}-tcp/server.json').read_text())
offset=control['pre_rf_clock_calibration']['ue']['selected']['host_ahead_seconds']
traces,status=read_trace(raw/'ue/radio.log','ue',offset)
ordered=sorted(traces,key=lambda x:x['line']);positions=[x['line']for x in ordered]
failures=sorted((x for x in traces if x['tag']==2 and x.get('crc')==0),key=lambda x:x['corrected_wall_s'])
failed_times=[x['corrected_wall_s']for x in failures]
start=result['started_unix'];groups=collections.defaultdict(list)
text=(raw/'ue/radio.log').read_text(encoding='utf8',errors='replace')
for line_no,line in enumerate(text.splitlines(),1):
 m=re.search(r'discard NR PDU rcvd_count=(\d+), entity->rx_deliv (\d+),sdu_in_list (\d+)',line)
 if not m:continue
 count,deliv,inlist=map(int,m.groups());assert count<deliv and inlist==0
 i=bisect.bisect_left(positions,line_no);near=ordered[max(0,i-1):min(len(ordered),i+1)]
 assert near
 groups[deliv].append({'count':count,'line':line_no,'coarse_emission_time':statistics.mean(x['corrected_wall_s']for x in near),
                      'neighbor_harq_time_spread_ms':(max(x['corrected_wall_s']for x in near)-min(x['corrected_wall_s']for x in near))*1000})
summaries=[]
for deliv,rows in groups.items():
 t=statistics.mean(x['coarse_emission_time']for x in rows);i=bisect.bisect_right(failed_times,t)
 prior=failures[max(0,i-3):i]
 summaries.append({'records':len(rows),'unique_count':len(set(x['count']for x in rows)),
  'count_first':min(x['count']for x in rows),'count_last':max(x['count']for x in rows),'rx_deliv':deliv,
  'sequence_lag_counts':[min(deliv-x['count']for x in rows),max(deliv-x['count']for x in rows)],
  'approximate_log_emission_seconds_from_command_start':t-start,
  'neighbor_trace_spread_ms_max':max(x['neighbor_harq_time_spread_ms']for x in rows),
  'preceding_three_sampled_crc_failures_not_count_matched':[{'estimated_event_delta_ms':(t-x['corrected_wall_s'])*1000,
       'frame':x.get('dl_f'),'slot':x.get('dl_s'),'rv':x.get('rv'),'mcs':x.get('mcs'),'tbs_bits':x.get('tbs_bits')}for x in prior]})
streams=[s for i in server['intervals']for s in i['streams']if s.get('sender')]
timers=[l for l in text.splitlines()if 't_reordering_start =' in l and 't_current =' in l]
report={'case':case,'scope':'Local only; full radio COUNT warnings and sparse CRC context, not per-packet tracing',
 'receiver_mbps':result['receiver_mbps'],'receiver_full_window':result['full_window'],
 'pdcp_late_records':sum(len(v)for v in groups.values()),'pdcp_unique_counts':len({x['count']for rows in groups.values()for x in rows}),
 'rx_deliv_groups':len(groups),'group_size_histogram':dict(collections.Counter(len(x)for x in groups.values())),
 'tcp_retransmits':sum(x['retransmits']for x in streams),'tcp_intervals_with_retransmit':sum(x['retransmits']>0 for x in streams),
 'tcp_interval_count':len(streams),'cwnd_median_bytes':statistics.median(x['snd_cwnd']for x in streams),
 'rtt_median_us':statistics.median(x['rtt']for x in streams),'timer_start_expiry_debug_lines':len(timers),
 'sampled_crc_failures_all_session':len(failures),'actual_gap_age_ms':None,'proven_100_to_200ms_recovery_count':None,
 'groups':sorted(summaries,key=lambda x:x['approximate_log_emission_seconds_from_command_start']),
 'source_explanation':{
  'rlc':'nr_rlc_entity_am.c223-232 delivers any fully reassembled SN immediately; x==rx_next at240 only controls window advancement/cleanup, not delivery permission.',
  'pdcp':'nr_pdcp_entity.c198-200 starts t-Reordering.393-448 expires after configured timer and advances rx_deliv across the gap;145-149 then rejects late COUNT. No receiver out-of-order enable flag is needed for the RLC behavior.',
  'age_limit':'No first-missing COUNT timestamp, timer-start/expiry record, RLC-SN mapping, or TCP sequence mapping was captured. A sequence lag is not a time age. Three preceding sampled CRC failures are context only; stride31 excludes most feedback opportunities.',
  '200ms_hypothesis':'100->200 can retain later PDUs for an additional100ms and rescue original gaps resolved during that interval; this trace cannot count how many qualify. Unresolved gaps and unrelated loss remain. Extra head-of-line wait can increase application latency.'},
 'limitations':['Async trace emission prevents treating adjacent log lines as strict event-time bounds.','COUNT234 and retrans234 agreement supports a testable interaction; it does not prove a bijective packet mapping.','No restart or security/PDCP context-reset event observed in this case; duplicate/malicious packet hypotheses were not formally excluded.'],
 'provenance':{str(p.relative_to(R)):hashlib.sha256(p.read_bytes()).hexdigest()for p in [raw/'ue/radio.log',R/'evidence'/f'{case}-tcp/server.json',R/'evidence'/f'{case}-control/outcome.json',R/'audit_vendor_rf/bearer_source_gnb/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c',R/'audit_vendor_rf/bearer_source_gnb/openair2/LAYER2/nr_pdcp/nr_pdcp_entity.c']}}
out=R/'audit_validity_20261114/cap18224-pdcp-gap-evidence.json';out.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
print(json.dumps({k:v for k,v in report.items()if k not in ('groups','provenance','source_explanation','limitations')}))
print(json.dumps({'first_groups':report['groups'][:2],'last_groups':report['groups'][-2:]}))
