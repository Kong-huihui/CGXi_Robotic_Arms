"""Read-only PHY/queue comparison, preserving the timed-out receiver result."""
from pathlib import Path
import json
HERE=Path(__file__).resolve().parent
source=HERE/'compare_233_234.py'
code=source.read_text().split("\nrows=[one(case)",1)[0]
ns={'__file__':str(source)};exec(compile(code,str(source),'exec'),ns)
rows=[ns['one'](c) for c in ('uplink233','uliter235')]
for row in rows:
 root=ns['ROOT'];case=row['case'];result=ns['load'](root/'evidence'/(case+'-tcp')/'result.json')
 row['client_exit']=result['client_exit']
 row['ldpc_live_proof']=ns['load'](root/'private_snapshots/recent'/case/'gnb/ul-outcome-verification.json').get('ldpc_iteration_verification','Native implicit8 baseline')
 row['radio_sessions']={role:ns['load'](root/'private_snapshots/recent'/case/role/'session.json') for role in ('gnb','ue')}
 raw=(root/'evidence'/(case+'-tcp')/'server.json').read_text(errors='replace')
 row['server_output_valid_json']=True
 try:json.loads(raw)
 except json.JSONDecodeError:row['server_output_valid_json']=False
 row['server_warning_size_mismatch']='Size of data read does not correspond to offered length' in raw
 report=row['periodic_requested_window']
 report['periodic_mean_mcs']=sum(r['mcs'] for r in report['rows'])/len(report['rows'])
report={'schema':1,'local_read_only':True,'cases':rows,'scope':'Requested sender60s periodic radio samples versus separately labeled lifetime after5000 cold counters. No valid receiver throughput assigned to235.',
 'conclusions':[
 '235 has no final receiver result and client timeout124; the sender2.05884Mbps over74.867696seconds is diagnostic application-write accounting only.',
 'Changing the decoder iteration budget does not promise every failed codeword can decode: actual MCS and first-transmission CRC counts below determine whether usable scheduling changed.',
 'A single sequential comparison does not separate link drift, RF, estimator, quantization or realtime causes. Native budget proof establishes configuration, not iterations consumed per codeword.',
 'Do not adopt16 based on reduced TCP retransmissions alone; long queues and an incomplete measurement can suppress/shift retransmissions while making service latency worse.'
 ]}
path=HERE/'uplink233-uliter235-comparison.json';path.write_text(json.dumps(report,indent=2)+'\n')
small=[]
for r in rows:
 small.append({'case':r['case'],'receiver':r['receiver'],'client_exit':r['client_exit'],'full_window':r['full_window'],'MCS':r['periodic_requested_window']['mcs_counts'],'meanMCS':r['periodic_requested_window']['periodic_mean_mcs'],'BLER':r['periodic_requested_window']['bler'],'MAC_goodput':r['periodic_requested_window']['mac_goodput_mbps'],'first_tx':{k:r['process_UL_cold_export']['windows']['after5000'][k] for k in ('first_transmissions','first_tx_failures','first_tx_failure_fraction','first_tx_dtx')},'RTT_ms':r['sender_interval_RTT_ms'],'zero_application_intervals':r['sender_zero_application_write_intervals'],'NIC':r['active_NIC_deltas']})
print(json.dumps({'report':str(path),'cases':small},indent=2))
