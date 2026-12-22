"""Collect radio, image load and UE-monotonic timing evidence without copying private captures."""
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
WORK = APP.parent
sys.path.insert(0, str(APP / 'latency_review'))
from compare_sessions import session,stats

def load(path):
    return json.loads(path.read_bytes())

def observation_stages(directory,prefix):
    attempts={a['capture_ns']:a for a in load(directory/(prefix+'attempts.json')) if a.get('accepted')}
    stages={k:[] for k in ['acquisition_ms','encoding_and_request_setup_ms','transport_and_remote_processing_ms']}
    for line in (directory/(prefix+'control.jsonl')).read_text().splitlines():
        if not line.strip():continue
        control=json.loads(line);a=attempts.pop(control['capture_ns'],None)
        if not a:continue
        stamps=[a['capture_ns'],control['capture_end_ns'],a['send_ns'],a['received_ns']]
        assert stamps==sorted(stamps)
        for key,left,right in zip(stages,stamps,stamps[1:]):stages[key].append((right-left)/1e6)
    return {key:stats(times) for key,times in stages.items()}

def episode_windows(directory,baseline):
    """Compare every full 30 s window to the historical 30 s episode."""
    load_ue=lambda name: load(directory/('ue-controller-'+name))
    summary=load_ue('summary.json');start=summary['started_monotonic_ns']
    count=int(summary['elapsed_seconds']//30)
    if not count:return None
    windows=[{'samples':[],'failures':0,'gaps':0} for _ in range(count)]
    for a in load_ue('attempts.json'):
        i=(a['capture_ns']-start)//30_000_000_000
        if not 0<=i<count:continue
        if a.get('accepted'):windows[i]['samples'].append(a['e2e_ms'])
        else:windows[i]['failures']+=1
    previous=None
    for line in (directory/'ue-controller-control.jsonl').read_text().splitlines():
        if not line.strip():continue
        now=json.loads(line)['monotonic_ns'];i=(now-start)//30_000_000_000
        if previous is not None and 0<=i<count and now-previous>250_000_000:windows[i]['gaps']+=1
        previous=now
    comparable=[w for w in windows if w['samples'] and not w['failures']]
    reference=baseline['accepted_e2e_ms']
    return dict(full_30_second_windows=count,with_responses_and_no_failed_request=len(comparable),
                without_output_gap_above_250ms=sum(w['gaps']==0 for w in comparable),
                mean_at_or_below_old_episode=sum(stats(w['samples'])['mean']<=reference['mean'] for w in comparable),
                p95_at_or_below_old_episode=sum(stats(w['samples'])['p95']<=reference['p95'] for w in comparable),
                scope='All full windows from application start. Requests are indexed by observation start; output gaps by the later timestamp. Old short episode is a descriptive reference.')

def main():
    baseline = session('X310', APP/'old_app/evidence/demo60k/full_success/controller', '', '060000/50')
    baseline['observation_stages']=observation_stages(APP/'old_app/evidence/demo60k/full_success/controller','')
    historical=APP/'old_app/evidence/stability_20261109/parallel_rf_replay'
    old_responses=load(historical/'controller/responses.json')
    old_replay=session('X310 prior replay',historical/'controller','','prior-model/'+str(len(old_responses[0]['actions'])))
    old_replay['route']=load(historical/'dds/route.json')
    old_replay['model_id']=old_responses[0]['model_id']
    rows = []
    cases={p.name for p in (APP/'evidence').glob('blind[0-9][0-9]_*')}
    for manual in HERE.glob('manual-shadow-*.json'):
        cases.add(load(manual)['case'])
    cases.update(p.parent.name.removesuffix('-control') for p in (WORK/'evidence').glob('blind[0-9][0-9]_*-control/outcome.json'))
    for case in sorted(cases):
        directory=APP/'evidence'/case
        result = directory/'application-result.json'
        outcome = directory/'radio-control-outcome.json'
        if not outcome.exists():
            outcome = WORK/'evidence'/(case+'-control')/'outcome.json'
        if not outcome.exists():
            continue
        radio = load(outcome)
        row = {'case': case, 'radio_cleanup':radio.get('cleanup'), 'radio_failure':radio.get('failure')}
        if result.exists():
            app = load(result)
            row['recorded_fixture']=app.get('recorded_fixture')
            row['image_reader_feedback_ms']=app.get('image_feedback_ms',5)
            row['image_tcp']=app.get('image_tcp','host default')
            proof=directory/'ue-dds-image-transport.json'
            row['verified_image_transport']=app.get('image_transport_proof') or (load(proof) if proof.exists() else None)
            trip=directory/'ue-radio-guard-trip.json'
            row['ue_guard_trip']=load(trip) if trip.exists() else None
            row['guards']={}
            for role in ('gnb','ue'):
                guard_file=directory/(role+'-radio-guard.json')
                guard=load(guard_file) if guard_file.exists() else None
                if guard and guard.get('heartbeat_storage'):
                    row['guards'][role]={'storage':guard['heartbeat_storage'],'closed':guard.get('closed'),
                                         'max_publication_interval_ms':guard['max_publication_interval_ns']/1e6}
            row['completion_status']=app.get('status');row['application_error']=app.get('error')
            row['capture_audit']={role:{'user_plane_tcp_packets':planes[0]['counts']['tcp_packets'],
                                 'management_port_packets':planes[1]['counts']['packets']}
                                 for role,planes in app.get('capture_audit',{}).items() if len(planes)==2}
            row.update(profile=app.get('radio_profile_sha256'), image_visible=app.get('image_visibility_sanity_passed'),
                       user_plane_deadline_verified=app.get('user_plane_and_deadline_verified'),
                       data_interfaces={role:h['interface'] for role,h in app.get('hosts',{}).items() if 'interface' in h},
                       app_commit=app.get('application_git'), requested_seconds=app.get('requested_seconds'))
            if (directory/'ue-controller-summary.json').exists() and load(directory/'ue-controller-summary.json'):
                row.update(session(case,directory,'ue-controller-','060000/50'))
                row['observation_stages']=observation_stages(directory,'ue-controller-')
                row['episode_windows']=episode_windows(directory,baseline)
                base=load(directory/'ue-controller-summary.json')['started_monotonic_ns']
                by_minute={}
                for attempt in load(directory/'ue-controller-attempts.json'):
                    minute=(attempt['capture_ns']-base)//60_000_000_000
                    by_minute.setdefault(minute,[]).append(attempt)
                row['minutes']=[{'minute':m,'requests':len(attempts),'accepted_ms':stats([a['e2e_ms'] for a in attempts if a.get('accepted')])} for m,attempts in sorted(by_minute.items())]
        snapshots = WORK/'private_snapshots/recent'/case
        gnb_manifest=snapshots/'gnb/manifest.json'
        if gnb_manifest.is_file():
            declared=load(gnb_manifest)
            row['idle_grant_frames_override']=declared['experiment_options'].get('so101_idle_frames')
            row['announced_candidates_config']=declared['experiment_options'].get('so101_uess_candidates')
            row['tdd_pattern']=declared.get('tdd_profile',{}).get('name')
        for role in ('ue','gnb'):
            log = snapshots/role/'radio.log'
            if not log.exists():
                continue
            data = log.read_bytes(); s = data.decode(errors='replace')
            row[role+'_log_sha256'] = hashlib.sha256(data).hexdigest()
            if role=='ue':
                row['native_crc'] = re.findall(r'BLIND_SSB_CRC_OK[^\r\n]+',s)
                row['ue_specific_candidates'] = []
                for section in re.findall(r'<SearchSpace>.*?</SearchSpace>',s,re.S):
                    node = ET.fromstring(section)
                    if node.find('.//ue-Specific') is None:
                        continue
                    counts=[int(list(node.find(f'nrofCandidates/aggregationLevel{l}'))[0].tag[1:]) for l in (1,2,4,8,16)]
                    if counts not in row['ue_specific_candidates']:
                        row['ue_specific_candidates'].append(counts)
                row['steady_pbch_failure_count']=s.count('Error decoding PBCH')
        rows.append(row)
    data={'metric':'UE monotonic observation start to validated action-block receipt, linear p95 over accepted responses; failed requests recorded separately. Replay starts with an in-memory real recorded observation and omits live acquisition. Zero motor writes in new cases.',
          'baseline':baseline,'historical_replay':old_replay,'runs':rows}
    reviewed={r['case'] for r in rows}
    reviewed.update(p.parent.name.removesuffix('-control') for p in (WORK/'evidence').glob('rfblind_recover*-control/outcome.json'))
    data['al8_cold_starts']=[]
    for case in sorted(reviewed):
        snap=WORK/'private_snapshots/recent'/case
        manifest=snap/'gnb/manifest.json'
        if not manifest.is_file():continue
        options=load(manifest)['experiment_options']
        if options.get('so101_uess_candidates')!=[0,0,0,2,0] or options.get('so101_idle_frames')!=1:continue
        files=load(snap/'ue/manifest.json')['files']
        ue_sha,=[v for k,v in files.items() if k.endswith('/nr-uesoftmodem')]
        assert ue_sha=='ee64cf51af3c9f515ab1385e96687b0a387b50e1cd5b44a726a67a401545febe'
        log=(snap/'ue/radio.log').read_bytes()
        data['al8_cold_starts'].append(dict(case=case,pdu_accepted=b'PDU Session Establishment Accept' in log,
                                             ue_log_sha256=hashlib.sha256(log).hexdigest()))
    (HERE/'live-results.json').write_text(json.dumps(data,indent=2)+'\n',newline='\n')
    for r in [baseline,*rows]:
        print(r['case'],r.get('accepted'),r.get('requests'),r.get('accepted_e2e_ms'),r.get('gaps_over_250ms'),r.get('image_visible'))

if __name__=='__main__':
    main()
