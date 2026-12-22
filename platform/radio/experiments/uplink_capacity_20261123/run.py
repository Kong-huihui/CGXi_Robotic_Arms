"""Run and verify a bounded single-flow real-air capacity experiment."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0,str(ROOT))
from analyze_tcp_windows import summarize
from nr_tdd_profile import binding, verify_received
from run_communication_profile import clock_calibration, validate_continuity
from so101_radio_profile import command, select, CURRENT_PROFILE
from ul_capacity_config import PROFILES
from verify_tcp_capacity import verify as verify_tcp_capacity

UE_EVENTS={
    'initial_sync':b'Initial sync successful','T310_expired':b'T310 expired','RF_write_failures':b'Failed to write to RF:',
    'TX_timestamp_rejections':b'error: txaddr_offset ','PBCH_decode_failures':b'Error decoding PBCH',
    'rrc_idle':b'RRC moved into IDLE state','targeted_resync':b'Starting re-sync detection for target Nid_cell',
    'rx_realignment':b'Resynchronizing RX by','rrc_setup_fallback':b'Recived RRCSetup in response to RRCReestablishment request',
    'fatal_assertions':b'Assertion ('}


def ue_service_events(logs, outcome, result, directory):
    offset, uncertainty=clock_calibration(outcome,'ue',result['started_unix'])
    client=json.loads((directory/'client.json').read_bytes())
    second=client['start']['timestamp']['timesecs']-offset
    receiver=result['receiver']
    start=second+1+receiver['start']+uncertainty
    end=second+receiver['end']-uncertainty
    marks=[]
    for match in re.finditer(rb'(?m)^HARQ_LINK [^\r\n]*?\bwall_ns=(\d+)\b',logs):
        local_time=int(match[1])/1e9-offset
        if start<=local_time<=end:
            marks.append((match.start(),local_time))
    if len(marks)<2:
        return {'verified':False,'error':'Missing timestamped HARQ rows inside actual traffic window'}
    start_margin=marks[0][1]-start
    end_margin=end-marks[-1][1]
    verified=0<=start_margin<=2 and 0<=end_margin<=2 and marks[0][1]<marks[-1][1]
    interior=logs[marks[0][0]:marks[-1][0]]
    return {'verified':verified,'samples':len(marks),'observed_seconds':marks[-1][1]-marks[0][1],
            'interior_bound_margin_seconds':[start_margin,end_margin],
            'counts':{key:interior.count(marker) for key,marker in UE_EVENTS.items()},
            'scope':'Between timestamped UE HARQ rows within the conservative receiver interval; startup and operator teardown can appear in whole-process counts.'}


parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('case')
parser.add_argument('profile',choices=['baseline',*PROFILES])
parser.add_argument('--seconds',type=int,default=120)
parser.add_argument('--direction',choices=['ul','dl'],default='ul')
parser.add_argument('--congestion',choices=['bbr','cubic'],default='bbr')
parser.add_argument('--energy-candidate',action='store_true')
parser.add_argument('--prach-diagnostic',action='store_true')
parser.add_argument('--fine-tx',type=int,choices=[12,14,16])
parser.add_argument('--gnb-rx-shift',type=int,choices=[3,4],default=3)
parser.add_argument('--split-gnb-workers',action='store_true')
parser.add_argument('--ue-sync-gain',type=int,choices=[2,4],default=4)
parser.add_argument('--ue-dci-candidate',action='store_true')
parser.add_argument('--recover',action='store_true',help='One owned gNB outage of 30 seconds followed by downlink measurement')
parser.add_argument('--audit-only',action='store_true')
args=parser.parse_args()
assert re.fullmatch(r'ulcap_[A-Za-z0-9_]+',args.case)
case=args.case
cmd=command(case,args.seconds,CURRENT_PROFILE)
if args.recover:
    assert args.direction=='dl' and args.gnb_rx_shift==3, 'Recovery uses the reviewed downlink sequence and original receive scaling'
    radio_options=cmd.index('--radio-options')
    cmd[radio_options:radio_options]=['--recovery-cycles','1','--outage-seconds','30']
for flag,value in [('--direction',args.direction),('--congestion',args.congestion)]:
    cmd[cmd.index(flag)+1]=value
profile=select(CURRENT_PROFILE)
expected=copy.deepcopy(profile['expected'])
ue_build_sha=None
if args.ue_dci_candidate:
    assert args.fine_tx is None, 'The UE DCI candidate binds the original TX adapter'
    directory=HERE/'ue_dci'
    build_bytes=(directory/'built-manifest.json').read_bytes()
    build=json.loads(build_bytes)
    installed=json.loads((directory/'transaction-install.json').read_bytes())
    ue_build_sha=hashlib.sha256(build_bytes).hexdigest()
    assert build['status']=='isolated_built_not_installed' and build['protected_unchanged']
    assert build['changed_archive_members']==['NR_IF_Module.c.o']
    assert installed['status']=='installed_RF_OFF' and installed['receipt_sha256']==ue_build_sha
    path=next(p for p in expected['ue']['files'] if p.endswith('/nr-uesoftmodem'))
    assert expected['ue']['files'][path]==build['baseline_link_sha256']
    expected['ue']['files'][path]=build['candidate_main_sha256']
    assert installed['main_sha256']==installed['files']['ran/build-dpdkrf/nr-uesoftmodem']==build['candidate_main_sha256']
if args.ue_sync_gain == 2:
    cmd[cmd.index('--ue-sync-iq-gain4')]='--ue-sync-iq-gain2'
    ue=expected['ue']
    assert ue['env']['DPDKRF_UE_SYNC_IQ_GAIN']=='4' and ue['experiment_options'].pop('ue_sync_iq_gain4') is True
    ue['env']['DPDKRF_UE_SYNC_IQ_GAIN']='2'
    ue['experiment_options']['ue_sync_iq_gain2']=True
if args.split_gnb_workers:
    cmd.append('--gnb-tpool-split')
    gnb=expected['gnb']
    index=gnb['command'].index('--thread-pool')+1
    assert gnb['command'][index]=='14,15' and gnb['experiment_options']['gnb_tpool_split'] is False
    gnb['command'][index]='14,3'
    gnb['experiment_options']['gnb_tpool_split']=True
if args.gnb_rx_shift!=3:
    cmd[cmd.index('--gnb-rx-digital-shift')+1]=str(args.gnb_rx_shift)
    expected['gnb']['env']['DPDKRF_GNB_RX_SHIFT']=str(args.gnb_rx_shift)
assert not (args.energy_candidate and args.prach_diagnostic)
if args.energy_candidate or args.prach_diagnostic:
    directory='pusch_energy' if args.energy_candidate else 'prach'
    built=json.loads((HERE/directory/'built-manifest.json').read_bytes())
    assert built['status']=='isolated_built_not_installed' and built['protected_unchanged']
    gnb_exe=next(p for p in expected['gnb']['files'] if p.endswith('/nr-softmodem'))
    assert expected['gnb']['files'][gnb_exe]==built['baseline_link_sha256']
    expected['gnb']['files'][gnb_exe]=built['candidate_main_sha256']
if args.fine_tx is not None:
    cfg=expected['ue']
    path=next(p for p in cfg['files'] if p.endswith('/liboai_dpdkrfdevif.so'))
    assert cfg['files'][path]=='5001cd76c54cb11b6bd844f88b66f8752bc9338e88b742606f233af300e1fe95'
    cfg['files'][path]='fc66c3adcb8d823b892f36d1c59648dfadc731768a5891432080dbeb8bd0ba51'
    cfg['env']['DPDKRF_UE_TX_LINEAR_FACTOR']=str(args.fine_tx)
    cmd[cmd.index('--ue-tx-linear-factor')+1]=str(args.fine_tx)
proof=None
tdd='dl5ul4'
ue_candidates=[0,0,0,2,0]
if args.profile!='baseline':
    cmd.extend(['--ul-capacity-profile',args.profile])
    install=json.loads((HERE/'hook-install.json').read_bytes())
    proof=install['derived_configs'][args.profile]
    tdd=proof['tdd']
    ue_candidates=proof.get('uess_candidates',[0,0,0,proof['al8_candidates'],0])
    gnb=expected['gnb']
    key=next(p for p in gnb['files'] if p.endswith('/private/CASE/run.conf'))
    assert gnb['files'][key]==proof['parent_sha256']
    gnb['files'][key]=proof['config_sha256']
    gnb['experiment_options']['so101_ul_mcs_range']=proof['ul_mcs']
    gnb['experiment_options']['so101_uess_candidates']=ue_candidates
    if proof.get('gnb_chest_time') == 1:
        index=gnb['command'].index('--thread-pool')+2
        gnb['command'][index:index]=['--chest-time','1']
    if proof['max_low_prbs']!=135:
        assert gnb['experiment_options'].pop('ul_lower_band_only') is True

control=ROOT/'evidence'/(case+'-control')
if not args.audit_only:
    assert not control.exists(), 'Use a new case name'
    (HERE/(case+'-launch.json')).write_text(json.dumps({'command':cmd[4:], 'parent_profile_sha256':profile['sha256'],
        'capacity_config':proof,'energy_candidate':args.energy_candidate,'prach_diagnostic':args.prach_diagnostic,'fine_tx':args.fine_tx,
        'gnb_rx_shift':args.gnb_rx_shift,'split_gnb_workers':args.split_gnb_workers,'ue_sync_gain':args.ue_sync_gain,
        'ue_dci_build_sha256':ue_build_sha,'controlled_recovery':args.recover,'robot_actuation':False},indent=2)+'\n')
    done=subprocess.run(cmd,cwd=ROOT)
    cases=[case,case+'-g1'] if args.recover else [case]
    captured=subprocess.run([sys.executable,'-u','-X','utf8','collect_recent_cases.py',*cases],cwd=ROOT)
    if done.returncode or captured.returncode:raise SystemExit(done.returncode or captured.returncode)

measurement_dir=ROOT/'evidence'/(case+'-tcp')
result=json.loads((measurement_dir/'result.json').read_bytes())
outcome=json.loads((control/'outcome.json').read_bytes())
assert outcome['cleanup']=='owned_supervisors_exited'
assert outcome['upf_buffer']=='restored_original_getter'
assert result['direction']==args.direction and result['congestion']==args.congestion
assert result['requested_seconds']==args.seconds and result['streams']==1
assert result['ue_route'][0]['dev']=='oaitun_ue1' and result['gnb_route'][0]['dev']=='ogstun'
assert result['protocol']=='TCP' and not result.get('application_paced_tcp_mbps')

captures=ROOT/'private_snapshots/recent'/case
def normalize(v,session):return v.replace('/private/'+session+'/', '/private/CASE/')
if args.recover:
    assert outcome['recovery']['passed'] and outcome['recovery']['completed_cycles']==1
worker_binding=None
for role in expected:
    sessions=[case,case+'-g1'] if role=='gnb' and args.recover else [case]
    for session in sessions:
        manifest=json.loads((captures.parent/session/role/'manifest.json').read_bytes())
        observed={'command':[normalize(x,session) for x in manifest['command']], 'env':manifest['env'],
                  'files':{normalize(p,session):h for p,h in manifest['files'].items()},
                  'experiment_options':manifest['experiment_options']}
        diffs=[key for key in expected[role] if observed[key]!=expected[role][key]]
        assert not diffs, (role,session,'manifest fields differ',diffs)
        if role=='gnb' and proof is not None:
            assert manifest['ul_capacity_profile']==proof
    if result.get('full_window'):
        before=result['transport_before']['radio_threads'][role]
        after=result['transport_after']['radio_threads'][role]
        for key in ('pid','process_start_ticks','boot_id','exe_sha256'):
            assert before[key]==after[key], (role,key,'radio changed during test')
        assert before['exe_sha256']==manifest['files'][before['exe']]
        if role=='gnb':
            second_cpu=3 if args.split_gnb_workers else 15
            pins={'Tpool0_14':[14],f'Tpool1_{second_cpu}':[second_cpu]}
            workers=[{row['comm']:{'tid':row['tid'],'start_ticks':row['start_ticks'],'affinity':row['affinity']}
                      for row in shot['threads'] if row['comm'] in pins} for shot in (before,after)]
            assert workers[0]==workers[1] and {name:values['affinity'] for name,values in workers[0].items()}==pins
            worker_binding=workers[0]

raw=(captures/'ue/radio.log').read_bytes()
received=verify_received(raw,binding(tdd))
logs=re.sub(rb'\x1b\[[0-9;]*m',b'',raw)
tdas=set()
for item in re.findall(rb'<PUSCH-TimeDomainResourceAllocation>.*?</PUSCH-TimeDomainResourceAllocation>',logs,re.S):
    x=ET.fromstring(item)
    tdas.add((int(x.findtext('k2')), next(iter(x.find('mappingType'))).tag,
              int(x.findtext('startSymbolAndLength'))))
requested_k2=proof['min_rxtxtime'] if proof else 8
assert {(requested_k2,'typeB',41),(requested_k2,'typeB',55)} <= tdas
if tdd=='dl3ul6s10':
    assert all((offset,'typeB',41) in tdas for offset in (4,5,6))
searchspaces=[]
all_searchspaces={}
for item in re.findall(rb'<SearchSpace>.*?</SearchSpace>',logs,re.S):
    x=ET.fromstring(item)
    candidates=[int(next(iter(x.find(f'nrofCandidates/aggregationLevel{a}'))).tag[1:]) for a in (1,2,4,8,16)]
    identifier=int(x.findtext('searchSpaceId'))
    record=(int(x.findtext('controlResourceSetId')),x.findtext('monitoringSymbolsWithinSlot').strip(),candidates)
    assert all_searchspaces.setdefault(identifier,record)==record
    if x.find('searchSpaceType/ue-Specific') is None:continue
    searchspaces.append(candidates)
assert searchspaces and all(x==ue_candidates for x in searchspaces)
assert set(all_searchspaces)=={1,2,3,4,5}
assert all(s[0]==(0 if i<=4 else 1) and s[1]=='10000000000000' for i,s in all_searchspaces.items())
sets={}
for item in re.findall(rb'<ControlResourceSet>.*?</ControlResourceSet>',logs,re.S):
    x=ET.fromstring(item)
    sets[int(x.findtext('controlResourceSetId'))]=(x.findtext('frequencyDomainResources').count('1'),int(x.findtext('duration')))
assert sets=={1:(40,1)}
assert set(re.findall(rb'<controlResourceSetZero>(\d+)</controlResourceSetZero>',logs))=={b'12'}
assert set(re.findall(rb'<searchSpaceZero>(\d+)</searchSpaceZero>',logs))=={b'0'}
pdcch={'candidate_upper_bound':2*sum(sum(s[2]) for s in all_searchspaces.values())+7,
        'nonoverlapping_cce_upper_bound':8+sum(level*count for level,count in zip((1,2,4,8,16),ue_candidates)),
        'scope':'Single-slot bound, conservative two formats per configured candidate plus up to seven Type0 candidates; common spaces share 8-CCE CORESET0. Assumes received CORESET0 index12.'}
assert pdcch['candidate_upper_bound']<=36 and pdcch['nonoverlapping_cce_upper_bound']<=56
assert outcome['gnb_rx_burst_final']['passed'] and outcome['gnb_ul_outcome_final']['passed']
assert outcome['ue_ul_table_final']['verified']
gnb_log=(captures/'gnb/radio.log').read_bytes()
security={
    'gnb_selection': sorted(set((int(cipher),int(integrity)) for cipher,integrity in
                                  re.findall(rb'Selected security algorithms: ciphering (\d+), integrity (\d+)',gnb_log))),
    'ue_ciphering': sorted({x.decode() for x in re.findall(rb'<cipheringAlgorithm><(nea[0-3])/>',logs)}),
    'ue_integrity': sorted({x.decode() for x in re.findall(rb'<integrityProtAlgorithm><(nia[0-3])/>',logs)})}
assert security=={'gnb_selection':[(2,2)],'ue_ciphering':['nea2'],'ue_integrity':['nia2']}, 'RRC security selection differs'

report={'case':case,'profile':args.profile,'direction':args.direction,'congestion':args.congestion,
        'requested_seconds':args.seconds,'manifest_verified':True,'full_window':result.get('full_window',False),
        'receiver':result.get('receiver'),'receiver_mbps':result.get('receiver_mbps'),'error':result.get('error'),
        'sender_retransmissions':(result.get('sender') or {}).get('retransmits'),
        'cleanup':outcome['cleanup'],'tdd_received':received,'pusch_tda_received':sorted(tdas),
        'ue_specific_searchspaces':searchspaces,'pdcch_budget':pdcch,'rrc_security':security,
        'energy_candidate':args.energy_candidate,'prach_diagnostic':args.prach_diagnostic,
        'fine_tx':args.fine_tx,'gnb_rx_shift':args.gnb_rx_shift,
        'split_gnb_workers':args.split_gnb_workers,'ue_sync_gain':args.ue_sync_gain,
        'gnb_worker_affinities':worker_binding,
        'ue_dci_build_sha256':ue_build_sha,
        'controlled_recovery':outcome.get('recovery') if args.recover else None,
        'gnb_resource_and_timing_profile':proof,
        'UE_whole_process_events':{key:raw.count(marker) for key,marker in UE_EVENTS.items()},
        'scope':'Independent full-window single-flow actual receiver accounting over NR user plane.'}
if result.get('full_window'):
    try:
        windows=summarize(case)
        independent=verify_tcp_capacity(case)
    except (AssertionError,KeyError,ValueError) as exc:
        report['interval_validation_error']=type(exc).__name__+': receiver intervals failed integrity checks'
        report['full_window']=False
    else:
        report['worst60']=windows.get('minimum_rolling_60_interval_window')
        report['zero_receiver_intervals']=windows['zero_byte_intervals']
        report['all_receiver_bytes_in_intervals']=windows['all_received_bytes_accounted']
        report['independent_tcp_verification']=independent
        report['UE_traffic_interior_events']=ue_service_events(logs,outcome,result,measurement_dir)
    consistency=validate_continuity(result,outcome,control,measurement_dir,case,args.seconds,int(args.recover))
    report['continuity']=consistency
    if consistency['required'] and not consistency['passed']:
        report['full_window']=False
if args.direction=='ul' and args.seconds>=600:
    exact60=report.get('independent_tcp_verification',{}).get('worst_exact60_lower_bound') or {}
    events=report['UE_whole_process_events']
    interior=report.get('UE_traffic_interior_events',{})
    report['qualified_stable_50_mbps']=bool(
        report['full_window'] and report['continuity']['passed'] and report['all_receiver_bytes_in_intervals']
        and report['receiver_mbps']>=50 and exact60.get('lower_bound_mbps',0)>=50 and report['zero_receiver_intervals']==0
        and interior.get('verified') and all(interior['counts'][key]==0 for key in ('rrc_idle','rx_realignment'))
        and events['initial_sync']==1 and all(events[key]==0 for key in (
            'T310_expired','targeted_resync','rrc_setup_fallback','fatal_assertions',
            'RF_write_failures','TX_timestamp_rejections')))
(HERE/(case+'-audit.json')).write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report))
raise SystemExit(0 if report['full_window'] else 2)
