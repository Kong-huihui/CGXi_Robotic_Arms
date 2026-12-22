"""Local-only postprocessing of a completed long DL test. Never runs a finalizer that edits status/docs."""
from pathlib import Path
import argparse,hashlib,json,os,re,sys
ROOT=Path(__file__).resolve().parents[3];sys.path[:0]=[str(ROOT),str(ROOT/'audit_validity_20261114')]
from analyze_tcp_windows import summarize
from run_communication_profile import validate_continuity
from analyze_service_window import analyze as service_analyze
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def analyze(case):
    assert re.fullmatch('[A-Za-z0-9_-]+',case)
    os.chdir(ROOT);base=ROOT/'evidence';tcp=base/(case+'-tcp');control=base/(case+'-control')
    r=read(tcp/'result.json');o=read(control/'outcome.json');p=read(control/'profile-acceptance.json');client=read(tcp/'client.json')
    assert r['name']==case+'-tcp' and o['case']==p['case']==case and r['full_window'] is True and not r.get('error')
    assert r['protocol']=='TCP' and r['direction']=='dl' and r['streams']==1 and r['requested_seconds']>=600
    assert r['receiver']==client['end']['sum_received'];cycles=o.get('recovery',{}).get('completed_cycles',0)
    coverage=validate_continuity(r,o,control,tcp,case,r['requested_seconds'],cycles)
    windows=summarize(case);service_analyze(case);service=read(ROOT/'audit_validity_20261114'/(case+'-service-window.json'))
    memories={}
    for role in ('gnb','ue'):
        memory=read(control/(role+'-continuity-memory.json'))
        memories[role]={'case':memory['case'],'pid':memory['pid'],'start_ticks':memory['start_ticks'],
            'samples':memory['samples'],'first_rss_kib':memory['first']['VmRSS'],'last_rss_kib':memory['last']['VmRSS'],
            'delta_rss_kib':memory['last']['VmRSS']-memory['first']['VmRSS'],'max_rss_kib':memory['max_rss_kib'],
            'first_threads':memory['first']['Threads'],'last_threads':memory['last']['Threads'],
            'max_sample_gap_seconds':memory['max_sample_gap_seconds'],'scope':'Five-second samples spanning main window; endpoint change does not establish a memory-leak slope'}
    recovery=None
    if cycles:
        proof=read(base/(case+'-recovery')/'result.json');assert proof['case']==case
        identity=proof['ue_identity'];recovery={'requested':proof['cycles_requested'],'passed':proof['passed'],'cycles':[]}
        for row in proof['cycles']:
            same=all(x['identity']==identity for x in [row['before'],row['before_restart'],row['after'],*row['observations']])
            recovery['cycles'].append({'index':row['index'],'passed':row.get('passed',False),'same_UE_identity_exact':same,
                'old_gnb_case':row['old_gnb_case'],'new_gnb_case':row['start']['case'],'actual_outage_seconds':row['actual_off_seconds'],
                'recovery_wall_seconds':row['recovery_wall_seconds'],'independent20s_receiver_Mbps':row['receiver']['receiver_mbps'],
                'independent20s_full_window':row['receiver']['full_window'],'recovery_kind':row['resynchronization_evidence']['recovery_kind'],
                'security_epoch_verified':row['security_after_recovery']['state_verified'],
                'PDCP_epoch_verified':row['pdcp_after_recovery']['state_verified']})
        recovery['same_UE_all_cycles']=all(x['same_UE_identity_exact'] for x in recovery['cycles'])
    rows=[x['sum'] for x in client['intervals']];zero=[{'start':x['start'],'end':x['end'],'seconds':x['end']-x['start']} for x in rows if x['bytes']==0]
    full_minutes=[x for x in windows['successive_60_interval_windows'] if 59.5<=x['seconds']<=60.5]
    result={'case':case,'full_receiver_window':{'seconds':r['receiver']['seconds'],'bytes':r['receiver']['bytes'],
        'receiver_Mbps':r['receiver']['bytes']*8/r['receiver']['seconds']/1e6,'congestion':r['congestion'],'retransmits':r['sender'].get('retransmits')},
        'rolling60_report_intervals_minimum':windows['minimum_rolling_60_interval_window'],
        'successive_full60_interval_windows':full_minutes,'full60_windows_above100':sum(x['receiver_mbps']>100 for x in full_minutes),
        'minimum_report_interval_Mbps':windows['per_interval_mbps']['min'],'zero_byte_report_intervals':zero,
        'report_interval_duration_range_seconds':[min(x['end']-x['start'] for x in rows),max(x['end']-x['start'] for x in rows)],
        'final_minus_report_interval_bytes':windows['final_minus_interval_bytes'],'sampled_coverage_rechecked':coverage,
        'RSS':memories,'recovery':recovery,'recorded_profile_acceptance':p,'cleanup':o.get('cleanup'),'UPF_restore':o.get('upf_buffer'),
        'UE_events_in_conservative_main_logspan':service['UE_event_observation'],
        'source_sha256':{str(x.relative_to(ROOT)):digest(x) for x in [tcp/'result.json',tcp/'client.json',control/'outcome.json',control/'profile-acceptance.json',Path(__file__)]},
        'limitations':['All startup/low-rate seconds are retained; no window stitching.','A report interval is approximately one second; rolling60 means60 complete reported intervals with its actual duration, not interpolated exact60s.','No zero report interval does not exclude subsecond interruptions.','Continuity samples establish process identity and coverage, not continuous packet delivery.','Recovery uses the same UE PID/start but restarts gNB and may establish a fresh RRC/security context.']}
    destination=Path(__file__).with_name(case+'-final-window-summary.json');destination.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    return {'output':str(destination),'receiver_Mbps':result['full_receiver_window']['receiver_Mbps'],'rolling_min_Mbps':result['rolling60_report_intervals_minimum']['receiver_mbps'],'zero_intervals':len(zero),'coverage_passed':coverage['passed'],'recorded_acceptance':p['acceptance_passed']}
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('case');print(json.dumps(analyze(a.parse_args().case)))
