"""Finish the RLC trial record from local collected evidence only."""
import hashlib
import json
from pathlib import Path

B=Path(__file__).parent;W=B.parents[1]
def read(p):return json.loads(p.read_text())
case='rlcon167'
analysis=read(W/'audit_vendor_rf/rlcon167-tcp-bbr-analysis.json')
result=read(W/'evidence/rlcon167-tcp/result.json')
outcome=read(W/'evidence/rlcon167-control/outcome.json')
windows=read(W/'evidence/rlcon167-tcp/receiver-windows.json')
server=read(W/'evidence/rlcon167-tcp/server.json')
rows=[json.loads(x) for x in (W/'private_snapshots/rlcon167_tcp_bbr_observer.jsonl').read_text().splitlines()]
samples=[(r,t) for r in rows for t in r.get('tcp_info',[]) if t.get('bytes_sent',0)>1000000]
offset=outcome['pre_rf_clock_calibration']['gnb']['selected']['host_ahead_seconds']
coverage=[samples[i][0]['unix']-offset-result['started_unix'] for i in (0,-1)]
gates={};manifests={}
for item in ['rlcoff166','rlcon167']:
    base=W/'private_snapshots/recent'/item/'gnb'
    gates[item]=read(base/'rlc-poll-verification.json')
    manifests[item]=read(base/'manifest.json')

def fields_for_case(name):
    r=read(W/'evidence'/(name+'-tcp')/'result.json')
    return {'case':name,'seconds':r.get('receiver',{}).get('seconds'),'receiver_mbps':r.get('receiver_mbps'),
            'tcp_retransmits':r.get('sender',{}).get('retransmits'),'full_window':r.get('full_window')}

def transport_for_case(name):
    r=read(W/'evidence'/(name+'-tcp')/'result.json')
    before=r['transport_before']['gnb']['ports']['0']['stats']['/ethdev/stats']
    after=r['transport_after']['gnb']['ports']['0']['stats']['/ethdev/stats']
    return {k:after[k]-before[k] for k in ('ipackets','imissed','ierrors','rx_nombuf')}

report={
 'case':case,'result':fields_for_case(case),
 'controls':[fields_for_case('rlcoff166'),fields_for_case('software159')],
 'gnb_transport_challenge':{name:transport_for_case(name) for name in ('software159','rlcon167')},
 'per_60_interval_receiver_mbps':[x['receiver_mbps'] for x in windows['successive_60_interval_windows']],
 'worst_rolling_60_interval_window':windows['minimum_rolling_60_interval_window'],
 'all_receiver_interval_bytes_accounted':windows['all_received_bytes_accounted'],
 'cleanup':{'measurement':outcome['measurement'],'cleanup':outcome['cleanup'],'upf_buffer':outcome.get('upf_buffer')},
 'mode_gates':{name:{k:gates[name][k] for k in ['state_verified','expected','observed','executable_sha256','timeout_execution_verified']} for name in gates},
 'same_main_off_on':gates['rlcoff166']['executable_sha256']==gates['rlcon167']['executable_sha256'],
 'command_equal_after_case_path_normalization':
      [s.replace('rlcoff166','CASE') for s in manifests['rlcoff166']['command']]==
      [s.replace('rlcon167','CASE') for s in manifests['rlcon167']['command']],
 'environment_differences_off_to_on':{k:[manifests['rlcoff166']['env'].get(k),manifests['rlcon167']['env'].get(k)]
      for k in set(manifests['rlcoff166']['env'])|set(manifests['rlcon167']['env'])
      if manifests['rlcoff166']['env'].get(k)!=manifests['rlcon167']['env'].get(k)},
 'observer':{
   'completed_exit':read(W/'audit_vendor_rf/rlcon167-tcp-bbr-observer-status.json')['exit'],
   'sample_count':571,'valid_data_samples':analysis['data_samples'],
   'approximate_coverage_seconds_after_local_measurement_dispatch':coverage,
   'clock_correction_host_ahead_seconds':offset,
   'coverage_limit':'First approximately31 seconds were not observed. Dispatch time precedes actual iperf data start by a small unmeasured amount. This does not claim full600s TCP_INFO coverage.',
   'phase_counts':analysis['phase_counts'],'max_consecutive_probe_rtt_samples':analysis['max_consecutive_probe_rtt_samples'],
   'rtt_range_us':analysis['ranges']['rtt_us'],'rtt_over_200ms_samples':len(analysis['rtt_over_200ms']),
   'snd_wnd_range':analysis['ranges']['snd_wnd'],'probes_range':analysis['ranges']['probes'],
   'rto_backoff_range':analysis['ranges']['backoff'],'rwnd_limited_us':analysis['ranges']['rwnd_limited_us'],
   'brief_probe_rtt_with_existing_flight':next(x[0] for x in analysis['probe_rtt_sample_runs'] if x[0]['inflight_proxy']>4),
   'self_cpu_ms_excludes_ss_children':analysis['observer_process_cpu_total_ms'],
 },
 'iperf_full_600s_sender_intervals':{
   'zero_byte_intervals':sum(x['sum']['bytes']==0 for x in server['intervals']),
   'below_1mbps_intervals':sum(x['sum']['bits_per_second']<1e6 for x in server['intervals']),
 },
 'interpretation':[
   'This600s ON validation exceeds100Mbps overall, in each disjoint60s window, and in the worst rolling60-interval window. It is a measured run, not a guarantee for all future workloads.',
   'The15–20s4MSS/linear-RTT/0.26Mbps recovery pattern from154/155/159 was not observed in167.',
   'The same-code offline tail-loss recovery test proves the old serial timeout mechanism is possible and the candidate avoids it in that scenario.',
   'Only initialized strategy is logged on the real radio. No actual timeout-selected-SN trace exists. Absence of a long pause in one ON run does not alone establish the causal production mechanism or permanence.',
   'OFF166 is a60s behavior control, not an equal600s outage-frequency comparison. Prior600s OFF159 has radio/run variability and no matching TCP_INFO observer.',
   'The167 imissed increment463718 is below159 increment1004614. Lower radio packet-loss challenge is a confound; successful167 cannot establish the candidate alone caused the improvement.',
   'Do not describe4058 TCP retransmissions as a loss-free link or confuse this result with historical200Mbps restoration.',
 ],
}
(B/'rlcon167-final-report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
audit=read(B/'audit-report.json')
audit['status']='DEPLOYED_OFF_CONTROL_AND_600S_ON_VALIDATION_COMPLETE'
audit['controlled_trial_summary']={k:report[k] for k in ['result','same_main_off_on','per_60_interval_receiver_mbps','worst_rolling_60_interval_window']}
(B/'audit-report.json').write_text(json.dumps(audit,indent=2),encoding='utf-8')
print(json.dumps({'saved':str(B/'rlcon167-final-report.json'),'coverage':coverage,
                  'receiver_mbps':result['receiver_mbps'],'mode_gates_both_passed':all(g['state_verified'] for g in gates.values()),
                  'environment_differences':report['environment_differences_off_to_on']}))
