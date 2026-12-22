"""Local-only transport and real UL outcome audit; no runtime/helper changes."""
from pathlib import Path
import json,statistics
HERE=Path(__file__).resolve().parent;source=HERE/'compare_233_234.py'
ns={'__file__':str(source)};exec(compile(source.read_text().split('\nrows=[one(case)',1)[0],str(source),'exec'),ns)
ROOT=ns['ROOT'];load=ns['load'];digest=ns['digest'];stats=ns['stats']
def audit(case):
 row=ns['one'](case);directory=ROOT/'evidence'/(case+'-tcp');client=load(directory/'client.json');server=load(directory/'server.json');result=load(directory/'result.json')
 ci=[r['streams'][0] for r in client['intervals'] if len(r.get('streams',[]))==1]
 si=[r['sum'] for r in server['intervals'] if r.get('sum')]
 end=client['end']['streams'][0]['sender'];rx=result['receiver'];tx=result['sender']
 row['TCP']={'actual_congestion':client['end']['sender_tcp_congestion'],'client_exit':result['client_exit'],'error':result['error'],
  'sender_seconds':tx['seconds'],'receiver_seconds':rx['seconds'],'receiver_mbps':rx['bits_per_second']/1e6,
  'strict_full_window':result.get('full_window'),'receiver_duration_beyond_sender_seconds':rx['seconds']-tx['seconds'],
  'sender_bytes':tx['bytes'],'receiver_bytes':rx['bytes'],'final_application_write_minus_receiver_bytes':tx['bytes']-rx['bytes'],
  'retransmits':tx['retransmits'],'RTT_ms':stats([r['rtt']/1000 for r in ci if 'rtt' in r]),
  'mean_RTT_ms_from_iperf':end['mean_rtt']/1000,'cwnd_bytes':stats([r['snd_cwnd'] for r in ci if 'snd_cwnd' in r]),
  'receiver_advertised_window_bytes':stats([r['snd_wnd'] for r in ci if 'snd_wnd' in r]),
  'sender_application_write_intervals':len(ci),'sender_zero_write_intervals':sum(r['bytes']==0 for r in ci),
  'receiver_interval_count':len(si),'receiver_zero_report_intervals':sum(r['bytes']==0 for r in si),
  'receiver_interval_duration_seconds':stats([r['seconds'] for r in si]),'receiver_interval_mbps':stats([r['bits_per_second']/1e6 for r in si]),
  'queue_scope':'Cwnd is a sender limit, not measured queue occupancy. RTT and excess receiver duration support queueing/backpressure inference; no RLC, qdisc or socket queue occupancy was sampled here. Final byte difference is accounting residual, not proven packet loss.'}
 row['radio_sessions']={role:{k:load(ROOT/'private_snapshots/recent'/case/role/'session.json').get(k) for k in ('exit','elapsed','external_stop','no_restart')} for role in ('gnb','ue')}
 row['provenance'][str((directory/'server.json').relative_to(ROOT))]=digest(directory/'server.json')
 return row
rows=[audit(c) for c in ('uplink233','ulbbr236')]
small=[]
for row in rows:
 cold=row['process_UL_cold_export']['windows']['after5000'];periodic=row['periodic_requested_window']
 small.append({'case':row['case'],'TCP':row['TCP'],'mcs_counts':periodic['mcs_counts'],'BLER':periodic['bler'],'MAC_goodput_Mbps':periodic['mac_goodput_mbps'],
  'first_tx':{k:cold[k] for k in ('first_transmissions','first_tx_failures','first_tx_failure_fraction','first_tx_dtx')},
  'odd19_first_tx_failure_fraction':next(p['fail_fraction'] for p in cold['round0_phase'] if p['parity']==1 and p['slot']==19),
  'first_tx_phase_after5000':cold['round0_phase'],'cold_counter_scope':'Process-relative callbacks after5000, not an exact TCP-time census; snapshot closure verified',
  'periodic_MCS_scope':row['periodic_requested_window']['timing_scope'].replace('Not per-PDU BLER and not valid full-window receiver acceptance.','Not per-PDU BLER; does not replace separate receiver full-window acceptance.'),
  'active_NIC':row['active_NIC_deltas'],'sessions':row['radio_sessions'],'provenance':row['provenance']})
manifest_pair={role:[load(ROOT/'private_snapshots/recent'/case/role/'manifest.json') for case in ('uplink233','ulbbr236')] for role in ('gnb','ue')}
binding={}
for role,(a,b) in manifest_pair.items():
 common={k:v for k,v in a['files'].items() if k in b['files']}
 binding[role]={'common_file_hashes_equal':all(b['files'][k]==v for k,v in common.items()),'common_files':common,'experiment_options_equal':a['experiment_options']==b['experiment_options'],
                'config_sha256':[next(v for k,v in m['files'].items() if k.endswith('.conf')) for m in (a,b)]}
report={'schema':1,'read_only_local':True,'cases':small,'unchanged_radio_bindings':binding,
 'interpretation':[
  '236 is a valid complete receiver window under the existing duration/error criteria, unlike233. This supports BBR transport behavior for this separate UL workload, not a higher calibrated PHY capacity.',
  'Much smaller cwnd and RTT, shorter receiver drain and zero TCP retransmissions are consistent with avoiding the deep queue built by saturated CUBIC. No layer-specific queue occupancy or one-way latency was captured.',
  'Periodic MCS remains low and real first-round CRC failure rates retain their phase dependence. Transport improvements do not establish removal of the physical/decoder bottleneck.',
  'Single sequential CUBIC/BBR comparisons are not randomized repeats; radio condition variation remains a confound. Maintain the completed DL95.32Mbps/hour baseline and report UL separately.'
 ],
 'existing_bounded_application_like_measurement_support':[
  {'entrypoint':'measure_throughput.py','control_entrypoint':'run_controlled_case.py','support':'Existing integer --udp-mbps1..300, --directionul|dl, --seconds1..3600, single stream whenUDP; fixed1200byte datagrams and address-bound real5G tunnel routes. Controlled runner performs owned session cleanup.','bounds':'A low offered rate such as1Mbps is already expressible without edits, but not executed in this audit. UDP is explicitly diagnostic and cannot pass TCP acceptance.','application_scope':'Can approximate a selected sustained datagram data rate; does not emulate small control packets, burst timing, ROS2 scheduling, actuator deadlines or robot execution.'},
  {'entrypoint':'measure_throughput.py','support':'Existing bounded TCP BBR/CUBIC,1..8streams, duration and direction; records sender RTT/cwnd and independent receiver throughput.','missing':'No TCP offered-rate/pacing/send-buffer CLI in the current harness; congestion algorithm choice is not explicit application-rate control.'},
  {'entrypoint':'recovery_probe.py:299','support':'Existing bound-interface two-packet ICMP reachability probe, -c2 -W1 -w3, following recovery.','application_scope':'Reachability only; insufficient latency distribution or load-dependent deadline validation.'},
  {'entrypoint':'ARCHITECTURE.md and timing/application_architecture/handover-dependency-map-20261116.txt','support':'Existing remote ROS2/Isaac/SO101 provenance is recorded.','missing':'No current joint robot workload validation or local generic per-message deadline benchmark was established by these throughput trials.'}
 ],'measurement_source_sha256':{str(p.relative_to(ROOT)):digest(p) for p in (ROOT/'measure_throughput.py',ROOT/'run_controlled_case.py',ROOT/'recovery_probe.py')}}
path=HERE/'uplink233-ulbbr236-comparison.json';path.write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'output':str(path),'sha256':digest(path),'case_count':len(small),'receiver236_mbps':small[1]['TCP']['receiver_mbps'],'receiver236_full_window':small[1]['TCP']['strict_full_window']},indent=2))
