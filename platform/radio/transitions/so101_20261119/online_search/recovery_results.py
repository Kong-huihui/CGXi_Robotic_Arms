"""Publish measured outage outcomes and refreshed identity checks, retaining the failed control."""
import hashlib,json,re
from pathlib import Path
from result import HERE,WORK

rows=[]
for d in sorted((WORK/'evidence').glob('rfblind_recover*-recovery')):
    case=d.name.removesuffix('-recovery')
    doc=json.loads((d/'result.json').read_bytes());r=doc['cycles'][0]
    outcome=WORK/'evidence'/(case+'-control')/'outcome.json'
    if not outcome.exists():continue
    log=WORK/'private_snapshots/recent'/case/'ue/radio.log'
    assert log.is_file()
    if 'outage_probe' not in r:
        rows.append(dict(case=case,passed=False,error=doc.get('failure'),actual_off_seconds=0,
                         ping_received_before=r['before_probe']['received'],seconds_from_restart_to_data=None,
                         outage_performed=False,ue_executable=doc['ue_identity']['exe_sha256'],
                         cleanup=json.loads(outcome.read_bytes()).get('cleanup')))
        continue
    row=dict(case=case,passed=doc['passed'],error=doc.get('failure'),actual_off_seconds=r['actual_off_seconds'],
             ping_received_before=r['before_probe']['received'],ping_received_during=r['outage_probe']['received'],
             probes_after_restart=len(r['recovery_probes']),last_probe_received=r['recovery_probes'][-1]['received'],
             seconds_from_restart_to_data=r.get('recovery_wall_seconds'),ue_executable=doc['ue_identity']['exe_sha256'],
             same_ue_process=all(o['identity']==doc['ue_identity'] for o in r['observations']),
             security_reverified=r.get('security_after_recovery',{}).get('state_verified',False),
             drb_reordering_reverified=r.get('pdcp_after_recovery',{}).get('state_verified',False),
             recovery_kind=r.get('resynchronization_evidence',{}).get('recovery_kind'),
             cold_and_targeted_crc=re.findall(r'BLIND_SSB_CRC_OK[^\r\n]+',log.read_text(errors='ignore')),
             tcp_validation_mbps=(r.get('receiver') or {}).get('receiver_mbps'),
             cleanup=json.loads(outcome.read_bytes()).get('cleanup'),
             detailed_recovery_sha256=hashlib.sha256((d/'result.json').read_bytes()).hexdigest())
    if row['passed']:
        assert row['same_ue_process'] and row['security_reverified'] and row['drb_reordering_reverified']
        assert row['last_probe_received']==2 and row['tcp_validation_mbps']>0
    rows.append(row)
seen={r['case'] for r in rows}
for outcome in sorted((WORK/'evidence').glob('rfblind_recover*-control/outcome.json')):
    case=outcome.parent.name.removesuffix('-control')
    if case in seen:continue
    control=json.loads(outcome.read_bytes())
    log=WORK/'private_snapshots/recent'/case/'ue/radio.log'
    data=log.read_bytes() if log.exists() else b''
    rows.append(dict(case=case,passed=False,error=control.get('failure'),outage_performed=False,
                     phase='initial_attach',actual_off_seconds=0,seconds_from_restart_to_data=None,
                     cold_crc_count=data.count(b'BLIND_SSB_CRC_OK'),pdu_accepts=data.count(b'PDU Session Establishment Accept'),
                     cleanup=control.get('cleanup')))
rows.sort(key=lambda row:row['case'])
for row in rows:
    case=row['case']
    manifest=WORK/'private_snapshots/recent'/case/'gnb/manifest.json'
    if manifest.is_file():
        settings=json.loads(manifest.read_bytes())['experiment_options']
        row['ue_search_space_candidates']=settings.get('so101_uess_candidates')
        row['idle_grant_frames_override']=settings.get('so101_idle_frames')
        row['gnb_manifest_sha256']=hashlib.sha256(manifest.read_bytes()).hexdigest()
(HERE/'recovery-proof.json').write_text(json.dumps({'cases':rows,'robot_application_started':False},indent=2)+'\n',newline='\n')
print([(r['case'],r['passed'],r['seconds_from_restart_to_data']) for r in rows])
