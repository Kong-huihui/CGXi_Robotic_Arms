"""Local sanitized comparison. Radio-log totals are explicitly not TCP-window counts."""
from pathlib import Path
import argparse,collections,hashlib,json,re,statistics
R=Path(__file__).resolve().parents[1]
load=lambda p:json.loads(p.read_text(encoding='utf-8'))
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def case(name):
 folder=R/'private_snapshots/recent'/name
 resultfile=R/'evidence'/(name+'-tcp')/'result.json'
 if not resultfile.exists() or not(folder/'ue/manifest.json').exists():return {'status':'not_collected'}
 result=load(resultfile);man=load(folder/'ue/manifest.json')
 control=load(folder/'ue/control-verification.json')
 control_states=[{'phase':x.get('phase'),'verified':x.get('state_verified'),'rx_hz':x.get('observed',{}).get('rx_hz'),
                  'attempts':x.get('attempts'),'retries':x.get('retries')}for x in control.get('records',[])]
 row={'status':'collected','tcp':{k:result.get(k)for k in ('requested_seconds','streams','protocol','congestion','full_window','receiver_mbps')},
      'tcp_result_sha256':sha(resultfile),'TCP_retransmits':result['sender'].get('retransmits'),'control_verified':control['state_verified'],
      'hardware_state':control_states,'manifest_files':man['files'],'experiment_options':man.get('experiment_options'),
      'reference_v2':{k:man.get('reference_reliable_v2',{}).get(k)for k in ('name','registration_sha256','adapter_sha256','runtime_verified')},
      'radio_log_whole_session':{},'measurement_transport_deltas':{}}
 for role in ('gnb','ue'):
  before=result['transport_before'][role]['ports'];after=result['transport_after'][role]['ports']
  row['measurement_transport_deltas'][role]={port:{key:after[port]['stats']['/ethdev/stats'][key]-data['stats']['/ethdev/stats'][key]
    for key in ('ipackets','opackets','imissed','ierrors','oerrors','rx_nombuf')}for port,data in before.items()}
  f=folder/role/'radio.log';text=f.read_text(encoding='utf-8',errors='replace')
  late=[tuple(map(int,m))for m in re.findall(r'discard NR PDU rcvd_count=(\d+), entity->rx_deliv (\d+),sdu_in_list (\d+)',text)]
  late=[m for m in late if m[0]<m[1] and m[2]==0]
  data={'sha256':sha(f),'PDCP_late_messages':len(late),'PDCP_unique_late_count':len({m[0]for m in late}),
        'PBCH_errors':text.count('Error decoding PBCH'),'SN_error_log_lines':len(re.findall(r'(?m)^.*(?:SN ERROR|SN error|SN Error)',text)),
        'carrier_offsets_hz':list(map(int,re.findall(r'carrier off\s+(-?\d+)\s+Hz',text,re.I)))}
  if role=='gnb':
   pattern=r'dlsch_rounds (\d+)/(\d+)/(\d+)/(\d+), dlsch_errors (\d+), pucch0_DTX (\d+) \(SNR ([\d.-]+)[+-][\d.]+ dB\), BLER ([\d.]+) MCS \((\d+)\) (\d+)'
   samples=[]
   for m in re.finditer(pattern,text):samples.append({'rounds':list(map(int,m.group(1,2,3,4))),'errors':int(m[5]),'DTX':int(m[6]),'pucch_snr':float(m[7]),'BLER':float(m[8]),'table':int(m[9]),'MCS':int(m[10])})
   data['MAC_records']=len(samples)
   if samples:
    data['first_MAC']=samples[0];data['last_MAC']=samples[-1]
    round_delta=[samples[-1]['rounds'][i]-samples[0]['rounds'][i] for i in range(4)]
    data['whole_session_counter_delta']={'rounds':round_delta,
     'errors':samples[-1]['errors']-samples[0]['errors'], 'DTX':samples[-1]['DTX']-samples[0]['DTX'],
     'round1_per_round0':round_delta[1]/round_delta[0] if round_delta[0] else None}
    heavy=[current for previous,current in zip(samples,samples[1:])if current['rounds'][0]-previous['rounds'][0]>=500]
    data['heavy_delta_records']={'definition':'>=500 new round0 attempts between adjacent retained MAC stats; not exact TCP time window',
     'n':len(heavy),'MCS_counts':dict(sorted(collections.Counter(s['MCS']for s in heavy).items())),
     'BLER_median':statistics.median(s['BLER']for s in heavy)if heavy else None}
  row['radio_log_whole_session'][role]=data
 gtp={}
 for role in ('gnb','upf'):
  before=result['transport_before']['gtp_udp'][role];after=result['transport_after']['gtp_udp'][role]
  assert before['pid']==after['pid'] and before['start_ticks']==after['start_ticks']
  left={s['inode']:s for s in before['sockets']};right={s['inode']:s for s in after['sockets']}
  assert left.keys()==right.keys()
  gtp[role]={'socket_drops':sum(right[i]['drops']-left[i]['drops']for i in left),'end_rx_queue_bytes':sum(s['rx_queue_bytes']for s in right.values())}
 row['measurement_transport_deltas']['gtp']=gtp
 server=load(resultfile.with_name('server.json'));client=load(resultfile.with_name('client.json'))
 row['tcp']['sender_rtt_usec']=[{k:s.get('sender',{}).get(k)for k in ('min_rtt','mean_rtt','max_rtt')}for s in server.get('end',{}).get('streams',[])]
 intervals=[s['sum']['bits_per_second']/1e6 for s in client.get('intervals',[])if not s['sum'].get('omitted',False)]
 row['tcp']['receiver_1sec_mbps']={'min':min(intervals),'median':statistics.median(intervals),'max':max(intervals),'under50':sum(x<50 for x in intervals),'samples':len(intervals)}if intervals else None
 return row

def equivalence(left_name,right_name):
 manifests={name:{role:load(R/'private_snapshots/recent'/name/role/'manifest.json')
  for role in ('gnb','ue')} for name in (left_name,right_name)}
 report={}
 for role in ('gnb','ue'):
  left,right=manifests[left_name][role],manifests[right_name][role]
  leftfiles,rightfiles=left['files'],right['files']
  leftmaps,rightmaps=left['mapped_libraries'],right['mapped_libraries']
  commonmaps=leftmaps.keys()&rightmaps.keys()
  samefile=lambda suffix:next(v for k,v in leftfiles.items() if k.endswith(suffix))==next(v for k,v in rightfiles.items() if k.endswith(suffix))
  canonical=lambda command:[x.replace('/private/'+left_name+'/', '/private/CASE/').replace('/private/'+right_name+'/', '/private/CASE/') for x in command]
  cmdleft,cmdright=canonical(left['command']),canonical(right['command'])
  report[role]={
   'configuration_bytes_equal':samefile('/run.conf' if role=='gnb' else '/nrue-ota.conf'),
   'lower_driver_bytes_equal':samefile('/libdpdkrf.so'),
   'common_mapped_library_count':len(commonmaps),
   'common_mapped_libraries_all_bytes_equal':all(leftmaps[k]==rightmaps[k] for k in commonmaps),
   'changed_common_mapped_libraries':[k for k in sorted(commonmaps) if leftmaps[k]!=rightmaps[k]],
   'command_diff_indices':[i for i,(a,b)in enumerate(zip(cmdleft,cmdright))if a!=b],
   'command_lengths_equal':len(cmdleft)==len(cmdright),
   'environment_differing_keys':[k for k in sorted(left['env'].keys()|right['env'].keys()) if left['env'].get(k)!=right['env'].get(k)],
  }
  if role=='gnb':
   report[role]['main_executable_bytes_equal']=samefile('/nr-softmodem')
   report[role]['adapter_bytes_equal']=samefile('/liboai_dpdkrfdevif.so')
  else:
   report[role]['intentional_command_differences']='Only selected executable and loader directory differ; all PHY command-line parameters and worker CPU list are identical.'
   report[role]['intentional_environment_differences']='LD_LIBRARY_PATH selects registered reference PHY/adapter. Own explicit DPDKRF_LDPC_INPUT_SHIFT=0 uses baseline arithmetic; reference lacks this newly added library option and its launch rejects setting it.'
 return report

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('cases',nargs='*',default=['own151','ref152']);a=p.parse_args()
 report={'scope':'Local only. TCP/port/GTP counters are bracketed measurement results; log MAC/PDCP totals span whole sessions. Traceoff has no paired CRC/ACK causal labels.',
  'cases':{name:case(name)for name in a.cases}}
 if a.cases==['own151','ref152']:
  report['configuration_and_binary_equivalence']=equivalence(*a.cases)
  report['interpretation']={
   'finding':'Registered reference UE with the same current lower driver, reliable hardware control, e6 workers, gNB binary/configuration and radio parameters did not restore historical 194-201 Mbps; it achieved 80.77 Mbps versus own 95.04 Mbps in this single pair.',
   'link_adaptation':'Reference used mostly MCS 13-17 in busy retained MAC intervals versus own mostly 16-21, with similar filtered BLER medians. Its lower measured rate is consistent with lower adaptive coding/modulation efficiency; no fixed upper-layer cap is demonstrated.',
   'transport_and_recovery':'Own had 78,944 gNB missed packets during the measurement versus reference 34,612, while both active UE RX and both GTP sockets had zero counter drops. Whole-session own PDCP late COUNTs 411 are close to TCP retransmits 412, while reference both zero. Different burst events/recovery make a single pair insufficient to isolate a PHY numerical or scheduling effect.',
   'frequency':'Acquisition corrections were -441 Hz and -358 Hz, with both resulting LO values confirmed by real hardware control responses. Their 83 Hz difference is not a measurement of residual CFO after correction.',
   'limits':['Not a replay of identical received IQ or identical host contention; cannot attribute every rate difference to source version.',
    'MAC and PDCP values span whole logs, not strict TCP windows. Buffered print order is not a timestamp.',
    'The inactive second UE port has expected missed counts and is excluded from active RF loss claims.',
    'Both runs disable HARQ causal trace, so a lower MCS alone does not distinguish channel conditions, estimation, quantization, residual timing, or decode-worker behavior.'],
   'conclusion':'This valid reference trial weakens the hypothesis that a regression unique to the current own UE protocol stack is the sole explanation for the historical 200 Mbps gap. It does not establish that either stack is intrinsically better.'}
 path=Path(__file__).with_name('reference-reliable-trial-comparison.json');path.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({k:{'status':v['status'],'Mbps':v.get('tcp',{}).get('receiver_mbps'),'TCP_retransmits':v.get('TCP_retransmits'),'UE_late':v.get('radio_log_whole_session',{}).get('ue',{}).get('PDCP_unique_late_count'),'wire':v.get('measurement_transport_deltas')}for k,v in report['cases'].items()}))
