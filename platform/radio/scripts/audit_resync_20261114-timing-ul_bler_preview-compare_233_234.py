"""Local-only comparison; failed full-window records stay failed."""
from pathlib import Path
import bisect,collections,hashlib,importlib.util,json,re,statistics,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
spec=importlib.util.spec_from_file_location('ul_cold',HERE.parent/'ul_outcome/analyze_ul_outcome.py');cold=importlib.util.module_from_spec(spec);spec.loader.exec_module(cold)
def load(p):return json.loads(p.read_text(encoding='utf8'))
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def stats(x):return {'n':len(x),'min':min(x),'median':statistics.median(x),'max':max(x)} if x else {'n':0}
def one(case):
 directory=ROOT/'evidence'/(case+'-tcp');result=load(directory/'result.json');client=load(directory/'client.json');control=load(ROOT/'evidence'/(case+'-control')/'outcome.json')
 log=ROOT/'private_snapshots/recent'/case/'gnb/radio.log';text=log.read_text(encoding='utf8');parsed=cold.parse(text)
 offsets={r:control['pre_rf_clock_calibration'][r]['selected']['host_ahead_seconds'] for r in ('ue','gnb')}
 uncertainty={r:control['pre_rf_clock_calibration'][r]['selected']['round_trip_seconds']/2 for r in ('ue','gnb')}
 epoch=client['start']['timestamp']['timesecs']-offsets['ue'];duration=client['start']['test_start']['duration']
 # Requested sender-duration interior only; receiver-drain duration remains separate.
 lo=epoch+1+uncertainty['ue'];hi=epoch+duration-uncertainty['ue']
 anchors=[];blocks=[];frame=None
 pattern=re.compile(r'ulsch_rounds (\d+)/(\d+)/(\d+)/(\d+), ulsch_errors (\d+), ulsch_DTX (\d+), BLER ([0-9.]+) MCS \((\d+)\) (\d+) .*? NPRB (\d+) SNR ([-0-9.]+).*? goodput ([0-9.]+) Mbps')
 for number,line in enumerate(text.splitlines(),1):
  if 'HARQ_LINK site=GNB_MAC ' in line:
   fields={k:int(v) for k,v in re.findall(r'(\w+)=(-?\d+)',line)}
   if fields.get('tag')==7:anchors.append({'line':number,**fields})
  m=re.search(r'\[NR_MAC\] Frame.Slot (\d+)\.(\d+)',line)
  if m:frame=tuple(map(int,m.groups()))
  m=pattern.search(line)
  if m:
   g=m.groups();blocks.append({'line':number,'frame':frame[0],'slot':frame[1],'rounds':list(map(int,g[:4])),'terminal_errors':int(g[4]),'dtx':int(g[5]),'bler':float(g[6]),'mcs_table':int(g[7]),'mcs':int(g[8]),'prb':int(g[9]),'snr_db':float(g[10]),'mac_goodput_mbps':float(g[11])})
 positions=[x['line'] for x in anchors];selected=[];excluded=collections.Counter()
 for row in blocks:
  i=bisect.bisect_left(positions,row['line'])
  if not 0<i<len(anchors):excluded['missing_two_sided_anchors']+=1;continue
  estimates=[]
  for a in (anchors[i-1],anchors[i]):
   delta=((row['frame']*20+row['slot']-a['f']*20-a['s']+10240)%20480)-10240
   estimates.append(a['wall_ns']/1e9-offsets['gnb']+delta*.0005)
  if abs(estimates[1]-estimates[0])>.25:excluded['inconsistent_radio_cycle']+=1;continue
  bounds=[min(estimates)-uncertainty['gnb'],max(estimates)+uncertainty['gnb']]
  if not(lo<=bounds[0]<=bounds[1]<=hi):excluded['not_definite_sender_window']+=1;continue
  selected.append({**row,'nominal_frame_bounds_from_sender_start':[v-epoch for v in bounds]})
 counts={}
 for window,row in parsed['windows'].items():
  phases=row['round0_phase'];ok=sum(p['ok'] for p in phases);fail=sum(p['fail'] for p in phases)
  counts[window]={**row,'first_transmissions':ok+fail,'first_tx_failures':fail,'first_tx_failure_fraction':fail/(ok+fail),'first_tx_dtx':sum(p['dtx'] for p in phases)}
 transport={}
 for role in ('gnb','ue'):
  before=result['transport_before'][role]['ports']['0']['stats']['/ethdev/stats'];after=result['transport_after'][role]['ports']['0']['stats']['/ethdev/stats']
  transport[role]={k:after[k]-before[k] for k in ('ipackets','opackets','imissed','ierrors','oerrors','rx_nombuf')}
 sender_intervals=[r['streams'][0] for r in client.get('intervals',[]) if len(r.get('streams',[]))==1]
 intervals=stats([r['rtt']/1000 for r in sender_intervals if 'rtt' in r])
 verification=load(log.with_name('ul-outcome-verification.json'))
 finalproof=load(log.with_name('ul-outcome-final.json'))
 return {'case':case,'receiver':result['receiver'],'sender':result['sender'],'full_window':result.get('full_window'),'error':result['error'],'cleanup':control['cleanup'],
  'live_UL_config':verification.get('ul_bler_target_verification','native default baseline (no explicit override)'),
  'periodic_requested_window':{'samples':len(selected),'mcs_counts':dict(collections.Counter(r['mcs'] for r in selected)),'bler':stats([r['bler'] for r in selected]),'mcs_table_counts':dict(collections.Counter(r['mcs_table'] for r in selected)),'prb_counts':dict(collections.Counter(r['prb'] for r in selected)),'mac_goodput_mbps':stats([r['mac_goodput_mbps'] for r in selected]),'snr_db':stats([r['snr_db'] for r in selected]),'rows':selected,'excluded':dict(excluded),'timing_scope':'Untimestamped periodic rows aligned only by consistent surrounding real GNB_MAC wall timestamps and their SFN/slot. Uses definite requested sender-duration interior, excluding1s client timestamp ambiguity. Not per-PDU BLER and not valid full-window receiver acceptance.'},
  'process_UL_cold_export':{'final':parsed['final'],'closure':parsed['bucket_total_matches_final'],'windows':counts,'failure_sample_groups':parsed['bounded_failure_sample_groups'],'success_samples':parsed['success_phase_samples'],'scope':parsed['scope']},
  'active_NIC_deltas':transport,'sender_interval_RTT_ms':intervals,'sender_zero_application_write_intervals':sum(r.get('bytes')==0 for r in sender_intervals),
  'provenance':{str(p.relative_to(ROOT)):digest(p) for p in (directory/'result.json',directory/'client.json',log,log.with_name('ul-outcome-final.json'),log.with_name('ul-outcome-verification.json'))}}

rows=[one(case) for case in ('uplink233','ulbler234')]
report={'schema':1,'local_read_only':True,'cases':rows,'interpretation':[
 'Both receiver reports exceed the requested60seconds and fail strict full-window acceptance. Neither is an adopted UL baseline.',
 'Periodic actual MCS and real first-round outcomes below test whether the threshold changed behavior; conditional low average BLER cannot alone establish every native EWMA/update decision.',
 'Cold after5000 counts are process-relative callback thresholds, not timestamp-isolated TCP windows. Bounded first100failure records do not give the complete MCS/RB failure distribution.',
 'A measured MCS change with additional CRC failures supports a real link/receiver limit, but does not identify RF, estimation, quantization or host timing as the physical cause.'
]}
old,new=rows
report['comparison']={
 'periodic_samples_each':46,
 'periodic_mean_MCS':[sum(r['mcs'] for r in c['periodic_requested_window']['rows'])/len(c['periodic_requested_window']['rows']) for c in rows],
 'MCS2_periodic_samples':[c['periodic_requested_window']['mcs_counts'].get(2,0) for c in rows],
 'after5000_first_tx_failure_percent':[100*c['process_UL_cold_export']['windows']['after5000']['first_tx_failure_fraction'] for c in rows],
 'odd19_first_tx_failure_percent':[100*next(p['fail_fraction'] for p in c['process_UL_cold_export']['windows']['after5000']['round0_phase'] if p['parity']==1 and p['slot']==19) for c in rows],
 'TCP_retransmissions':[c['sender']['retransmits'] for c in rows],
 'conclusion':'The native threshold produced more observed MCS2 scheduling, while real first-transmission CRC failures increased and multi-second TCP queueing persisted. This argues against a purely ignored-configuration or hysteresis-only explanation, but does not locate the physical/receiver/timing cause. Neither failed-duration result warrants adoption or a UL acceptance claim.',
 'confounding':'Single sequential runs with changing radio conditions; periodic MCS samples are not grant-weighted. The after5000 counter scope differs from the strict sender-window subset. No claim that every extra CRC failure was caused by the higher threshold.'}
destination=HERE/'uplink233-ulbler234-comparison.json';destination.write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'report':str(destination),'cases':[{'case':r['case'],'rx_mbps':r['receiver']['bits_per_second']/1e6,'full_window':r['full_window'],'mcs':r['periodic_requested_window']['mcs_counts'],'bler':r['periodic_requested_window']['bler'],'mac_goodput':r['periodic_requested_window']['mac_goodput_mbps'],'after5000':{k:r['process_UL_cold_export']['windows']['after5000'][k] for k in ('first_transmissions','first_tx_failures','first_tx_failure_fraction','first_tx_dtx')},'NIC':r['active_NIC_deltas']} for r in rows]},indent=2))
