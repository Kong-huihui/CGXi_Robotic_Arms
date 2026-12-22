"""Offline event/PHY timeline from cached logs; no connections or RF actions."""
import collections,json,re,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
OUT=Path(__file__).resolve().parent
ansi=re.compile(r'\x1b\[[0-9;]*m')
dl=re.compile(r'UE ([\da-f]+): dlsch_rounds (\d+)/(\d+)/(\d+)/(\d+), dlsch_errors (\d+), pucch0_DTX (\d+).*?BLER ([\d.]+) MCS \((\d+)\) (\d+).*?goodput ([\d.]+) Mbps')
ul=re.compile(r'UE ([\da-f]+): ulsch_rounds (\d+)/(\d+)/(\d+)/(\d+), ulsch_errors (\d+), ulsch_DTX (\d+).*?BLER ([\d.]+) MCS \((\d+)\) (\d+).*?NPRB (\d+) SNR ([\d.]+).*?goodput ([\d.]+) Mbps')
all_results={}
for case in ['clean102','quiet103','clean104']:
 base=ROOT/'private_snapshots/recent'/case
 lines={role:[ansi.sub('',x)for x in (base/role/'radio.log').read_text(errors='replace').splitlines()]for role in ['gnb','ue']}
 frames=[];rows=[];events=[];current=None;last=None;absframe=0
 for n,line in enumerate(lines['gnb'],1):
  m=re.search(r'Frame.Slot (\d+)\.(\d+)',line)
  if m:
   f=int(m[1]);absframe=f if last is None else absframe+(f-last)%1024;last=f
   current={'line':n,'sfn':f,'absolute_frame':absframe,'radio_seconds':absframe/100,'ues':{}}
   frames.append(current)
  if current is None:continue
  if m:=dl.search(line):
   v=m.groups();data={'line':n,'rounds':list(map(int,v[1:5])),'errors':int(v[5]),'dtx':int(v[6]),'bler':float(v[7]),'table':int(v[8]),'mcs':int(v[9]),'goodput_mbps':float(v[10])}
   current['ues'].setdefault(v[0],{})['dl']=data
  if m:=ul.search(line):
   v=m.groups();data={'line':n,'rounds':list(map(int,v[1:5])),'errors':int(v[5]),'dtx':int(v[6]),'bler':float(v[7]),'table':int(v[8]),'mcs':int(v[9]),'nprb':int(v[10]),'snr_db':float(v[11]),'goodput_mbps':float(v[12])}
   current['ues'].setdefault(v[0],{})['ul']=data
  for label,pattern in [('rx_sn',r'rx SN error'),('tx_bounds',r'txaddr_offset (-?\d+)'),('tx_timestamp',r'error: timestamp \((\d+)\)')]:
   if m:=re.search(pattern,line):
    ev={'line':n,'type':label,'after_absolute_frame':absframe,'radio_time_interval_s':[absframe/100,(absframe+128)/100]}
    if label=='rx_sn':
     s=re.search(r'last=(-?\d+), cur=(\d+)',line)
     if s:ev.update({'last_sn':int(s[1]),'cur_sn':int(s[2]),'gap_packets':int(s[2])-int(s[1])-1 if int(s[1])>=0 else None})
    if label=='tx_bounds':ev['offset_samples']=int(m[1])
    if label=='tx_timestamp':ev['hardware_sample_timestamp']=int(m[1]);ev['hardware_slot_mod20']=(int(m[1])%1228800)/61440
    events.append(ev)
 for frame in frames:
  for rnti,d in frame['ues'].items():
   if 'dl'in d:
    rows.append({'rnti':rnti,'absolute_frame':frame['absolute_frame'],'radio_seconds':frame['radio_seconds'],**d})
 first=rows[0]['absolute_frame'];previous={}
 for row in rows:
  row['seconds_from_first_attached_stat']=(row['absolute_frame']-first)/100
  key=row['rnti'];prev=previous.get(key)
  if prev:
   for direction in ['dl','ul']:
    if direction in row and direction in prev:
     cur=row[direction];old=prev[direction]
     cur['delta_rounds']=[a-b for a,b in zip(cur['rounds'],old['rounds'])]
     cur['delta_errors']=cur['errors']-old['errors'];cur['delta_dtx']=cur['dtx']-old['dtx']
  previous[key]=row
 ue_events=[];ue_stats=[];last_ue_abs=first
 for n,line in enumerate(lines['ue'],1):
  if m:=re.search(r'UE 0 RNTI ([\da-f]+) stats sfn: (\d+)\.(\d+)',line):
   rnti,f,slot=m[1],int(m[2]),int(m[3]);matches=[x for x in rows if x['rnti']==rnti and x['absolute_frame']%1024==f and x['absolute_frame']>=last_ue_abs-1]
   if matches:last_ue_abs=matches[0]['absolute_frame']
   ue_stats.append({'line':n,'rnti':rnti,'absolute_frame':last_ue_abs,'slot':slot})
  for label,pat in [('pbch_fail',r'Frame (\d+), slot (\d+).*Error decoding PBCH'),('sync_success',r'UE synchronized! decoded_frame_rx=(\d+)'),('ra_success',r'\[(\d+)\.(\d+)\]\[RAPROC\] 4-Step RA procedure succeeded'),('rar_failure',r'RAR reception failed'),('zero_pdu',r'received all 0 pdu'),('ra_failure',r'RA.*failed'),('rlf',r'RLF|radio link failure|Radio link failure')]:
   if m:=re.search(pat,line):
    ev={'line':n,'type':label,'last_stat_absolute_frame':last_ue_abs}
    if label in ['pbch_fail','ra_success','sync_success']:
     f=int(m[1]);candidate=round((last_ue_abs-f)/1024)*1024+f
     ev['sfn']=f;ev['absolute_frame_nearest_stat']=candidate
     if label!='sync_success':ev['slot']=int(m[2])
    ue_events.append(ev)
 groups=collections.Counter((e['type'],e['after_absolute_frame'])for e in events)
 bins=[{'type':k[0],'absolute_frame_interval':[k[1],k[1]+128],'count':v,'seconds_from_attach_stat':[(k[1]-first)/100,(k[1]+128-first)/100]}for k,v in sorted(groups.items(),key=lambda x:(x[0][1],x[0][0]))]
 counts=collections.Counter(e['type']for e in events)
 uecounts=collections.Counter(e['type']for e in ue_events)
 first_sn=min((e['line']for e in events if e['type']=='rx_sn'),default=None)
 summary={'gnb_events':dict(counts),'ue_events':dict(uecounts),'initial_attach_stat_absolute_frame':first,'distinct_rnti':[k for k in previous],
  'gnb_event_counts_before_first_ue_stat':dict(collections.Counter(e['type']for e in events if e['line']<rows[0]['dl']['line'])),
  'dl_mcs_histogram':dict(collections.Counter(r['dl']['mcs']for r in rows)),
  'dl_mcs_median':statistics.median(r['dl']['mcs']for r in rows),
  'first_ten_stats':[{'t':r['seconds_from_first_attached_stat'],'mcs':r['dl']['mcs'],'bler':r['dl']['bler'],'dl_dtx':r['dl']['dtx'],'dl_error':r['dl']['errors'],'goodput':r['dl']['goodput_mbps']}for r in rows[:10]],
  'last_stat':rows[-1],
  'timing_limitation':'MAC-stat counters provide128-frame/1.28s brackets for un-timestamped gNB errors; line ordering is approximate with asynchronous loggers. These are radio-relative seconds, not directly manifest walltime.'}
 result={'summary':summary,'gnb_stats':rows,'gnb_event_bins':bins,'gnb_events':events,'ue_stats':ue_stats,'ue_events':ue_events}
 (OUT/(case+'-timeline.json')).write_text(json.dumps(result,indent=2))
 all_results[case]=summary
(OUT/'recent-cases-summary.json').write_text(json.dumps(all_results,indent=2))
for case,d in all_results.items():
 print(case,json.dumps({k:v for k,v in d.items()if k not in ['last_stat','timing_limitation']},indent=2))
