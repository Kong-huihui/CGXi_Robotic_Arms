"""Local sanitized radio-log I/O comparison using hardware relative time."""
from pathlib import Path
import collections,hashlib,json,re,statistics
BASE=Path(__file__).resolve().parent;ROOT=BASE.parents[1]
def summary(case):
 path=ROOT/'private_snapshots/recent'/case/'gnb/radio.log'
 text=path.read_text(encoding='utf-8',errors='replace')
 first=re.search(r'first slot 0: g_rcv_packs (\d+),\s+slot_id (\d+), timestamp (\d+)',text)
 firstpack,firstslot,firstts=map(int,first.groups())
 sn=[tuple(map(int,m)) for m in re.findall(r'rx SN error \d+: sock=0, last=(\d+), cur=(\d+)',text)]
 logs=[tuple(int(v,16) if i==3 else int(v) for i,v in enumerate(m)) for m in re.findall(r'log rx total=(\d+); maxRx=(\d+); free=(\d+); seqN=0x([0-9a-fA-F]+);',text)]
 windows=[]
 for prev,row in zip(logs,logs[1:]):
  delta=(row[3]-prev[3])%(1<<32)
  if delta==1966080:windows.append({'packets':row[0],'missing_lower_bound':max(0,delta-row[0]),'max_rx':row[1],'free_polls':row[2]})
 ts=[tuple(map(int,m)) for m in re.findall(r'error: timestamp \((\d+)\) < slot0_timestamp \((\d+)\)',text)]
 offsets=collections.Counter(int(m) for m in re.findall(r'error: txaddr_offset (-?\d+)',text))
 ue=(ROOT/'private_snapshots/recent'/case/'ue/radio.log').read_text(encoding='utf-8',errors='replace')
 sessions={r:json.loads((ROOT/'private_snapshots/recent'/case/r/'session.json').read_text()) for r in ('gnb','ue')}
 return {'case':case,'gnb_log_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
  'session_elapsed':{r:s['elapsed'] for r,s in sessions.items()},
  'first_hardware_slot':firstslot,'first_hardware_timestamp':firstts,
  'printed_sn_error_events':len(sn),'printed_sn_missing_packet_lower_bound':sum(max(0,c-p-1) for p,c in sn),
  'first_printed_sn_error_seconds_after_firstslot':(sn[0][0]-firstpack*8)/480000 if sn else None,
  'timestamp_before_frame_events':len(ts),
  'first_timestamp_before_frame_seconds_after_firstslot':(ts[0][0]-firstts)/122880000 if ts else None,
  'timestamp_before_frame_deficit_samples_top':collections.Counter(b-a for a,b in ts).most_common(8),
  'txaddr_offset_top':offsets.most_common(8),'prach_job_past':text.count('PRACH job is in the past'),
  'full_hw_packet_windows':len(windows),'window_duration_seconds':4.096,
  'counter_packet_total':sum(w['packets'] for w in windows),
  'counter_missing_lower_bound':sum(w['missing_lower_bound'] for w in windows),
  'windows_with_missing':sum(w['missing_lower_bound']>0 for w in windows),
  'max_window_missing':max((w['missing_lower_bound'] for w in windows),default=0),
  'max_rx_histogram':dict(collections.Counter(w['max_rx'] for w in windows)),
  'first_windows':windows[:12],
  'ue_starting_sync_count':ue.count('Starting sync detection'),'ue_got_sync_count':ue.count('Got synch:'),
  'ue_cell_detected_count':ue.count('Cell Detected with GSCN'),
  'ue_pbch_errors':ue.count('Error decoding PBCH'),'ue_resync_handler_count':ue.count('SYNC REQ:'),
  'ue_rx_sn_error_count':ue.count('rx SN error'),
  'caveats':['stdout buffering prevents treating printed line order as strict wall-time; use hardware stamps for relative event time.',
    'RX counter windows can include CTRL packets, so sequence delta minus total is a lower bound. Missing records/interleaved log fragments are not imputed.',
    'First and last startup/shutdown partial windows omitted. These counters are software received-packet gaps, not a direct RF EVM or hardware delivery deadline measurement.',
    'Source limits SN printf to40 events per~20000 received packets, so printed-event sums are not the full loss count.']}
result={'comparisons':[summary(x) for x in ['long170','recovery175']],
 'conclusion':'The same classes of transport deficits exist in long170. Recovery175 has substantial later gaps, but its first approximately39 hardware seconds precede the first logged SN/timestamp errors and contain many clean counter windows. Later transport faults alone do not explain failure to acquire any cell from startup.',
 'next_discriminator':'Validate gNB actual final control state and initial emitted SSB on the translated channel; keep host-gap measurements separate from no-cell-detection evidence.',
 'remote_connections':False,'RF_started':False}
(BASE/'long170-recovery175-io-comparison.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps(result,indent=2))
