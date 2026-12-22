from pathlib import Path
import json,re,hashlib
root=Path(__file__).resolve().parents[1]
private=root/'private_snapshots/historical-runtime-20261103'
records=[]
for name,patterns in {
 'gnb_radio_during_tcp.txt':[r'^CMDLINE:',r'pdsch_AntennaPorts',r'Set TX antenna number',r'dlsch_rounds'],
 'ue_radio_during_tcp.txt':[r'^CMDLINE:',r'Set UE nb_rx_antenna']}.items():
 data=(private/name).read_bytes()
 for number,line in enumerate(data.decode(errors='replace').splitlines(),1):
  line=re.sub(r'\x1b\[[0-9;]*m','',line)
  if any(re.search(p,line) for p in patterns):records.append({'source':name,'line':number,'text':line,'source_sha256':hashlib.sha256(data).hexdigest()})
measurements=[]
for case in ('tcp_dl_1','tcp_dl_2'):
 client=json.loads((root/'evidence/supplier-20261103'/(case+'_client.json')).read_text(encoding='utf-8'))
 meta=json.loads((private/(case+'_meta.json')).read_text(encoding='utf-8'))
 measurements.append({'case':case,'protocol':client['start']['test_start']['protocol'],
  'reverse':client['start']['test_start']['reverse'],'num_streams':client['start']['test_start']['num_streams'],
  'receiver_seconds':client['end']['sum_received']['seconds'],'receiver_bytes':client['end']['sum_received']['bytes'],
  'receiver_mbps':client['end']['sum_received']['bits_per_second']/1e6,
  'command':meta['client_command'],'started_utc':meta['started_utc']})
report={'status':'Historical actual runtime evidence supports SISO, not two-layer DL.',
 'topology':{'gnb_tx_antennas':1,'gnb_rx_antennas':1,'pdsch_ports_N1_N2_XP':[1,1,1],'ue_rx_antennas':1,'ue_tx_antennas':1,
  'rank_inference':'A single configured DL transmit port and actual single UE RX chain rule out the 2-layer explanation. The retained excerpt does not log per-TB nrOfLayers, so rank1 is bounded by the runtime topology rather than directly traced each TB.'},
 'runtime_evidence':records,'actual_tcp_downlink_measurements':measurements,
 'direction':'UE-side iperf3 -R -P1 binds UE oaitun address and requests UPF server-to-UE single-stream TCP; sum_received is application delivery. These 194.09/200.98Mbps figures are not UDP offered load or uplink.',
 'limitations':'Retained startup/runtime summaries and measurement metadata were saved together by the November3 test; original temporary full live logs/configs are no longer available. No claim of exact per-packet time alignment from summary ordering.',
 'source_manifest':'historical_runtime_topology_source_manifest.json','raw_storage':'private_snapshots/historical-runtime-20261103 (not for Git)'}
(root/'audit_vendor_rf/historical_runtime_topology_report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'status':report['status'],'throughput_mbps':[x['receiver_mbps']for x in measurements],'runtime_evidence_lines':len(records)}))
