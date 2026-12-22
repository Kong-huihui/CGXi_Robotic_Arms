import hashlib
import json
from pathlib import Path

B = Path(__file__).parent
W = B.parents[1]

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def extract(source, name):
    start = source.index('static void ' + name)
    i = source.index('{', start); depth = 1; j = i + 1
    while depth:
        depth += (source[j] == '{') - (source[j] == '}'); j += 1
    return source[start:j]

sources=[]
for role in ['gnb','vendor_gnb','vendor_ue']:
    p=W/'audit_vendor_rf'/('bearer_source_'+role)/'openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c'
    f=extract(p.read_text(), 'check_t_poll_retransmit')
    sources.append({'role':role,'file_sha256':sha(p),'poll_function_sha256':hashlib.sha256(f.encode()).hexdigest()})
tests=json.loads((B/'isolated-test-results.json').read_text())
report={
 'status':'LOCAL_CANDIDATE_ONLY_NOT_DEPLOYED',
 'problem':'Under complete loss of a transmitted tail with no new SDUs, head-only t-PollRetransmit recovery can deliver one SDU per timeout without exposing the remaining gap to the receiver.',
 'standards':{
   'url':'https://www.etsi.org/deliver/etsi_ts/138300_138399/138322/18.01.00_60/ts_138322v180100p.pdf',
   'sections':['5.3.3.2','5.3.3.3','5.3.3.4','5.3.4'],
   'interpretation':'Both existing any-unacknowledged/head selection and highest outstanding selection are permitted. This is a recovery performance candidate, not a standards violation claim.'},
 'official_current_oai':{
   'url':'https://raw.githubusercontent.com/OPENAIRINTERFACE/openairinterface5g/develop/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c',
   'observed':'Still selects wait_list head in check_t_poll_retransmit; inspected 2026-11-14. Moving develop branch is not a pinned source hash.'},
 'supplier_comparison':sources,
 'candidate':{
   'env':'OAI_RLC_POLL_HIGHEST_SN','default':False,'accepted_enabled_value':'1',
   'scope':'All AM entities in the gNB process, including SRBs; the AM entity has no bearer/role discriminator. Deploy/rebuild only owned gNB. UE and reference binaries must remain byte-identical.',
   'before_sha256':sha(B/'source/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c'),
   'after_sha256':sha(B/'candidate_v2/nr_rlc_entity_am.c'),
   'selection':'Scan wait list using existing sn_compare_tx modulo TX_Next_Ack; retain the first segment of highest outstanding SN, not raw integer max and not an already-ACKed tx_next-1.',
   'ownership':'Detach every waiting segment of selected SN; preserve predecessor link and wait_end; reuse existing sorted retx insertion and exact header/data buffer accounting; never allocate/free payload in selection; increment shared SDU retx_count once.',
   'unchanged':'Eligibility, timer value/expiry comparison, force_poll, P bit serialization, POLL_SN handling, max-retx callback, segmentation, STATUS codec, receiver, locks, ABI and headers.',
   'empty_wait':'Enabled path returns with force_poll retained; no fictitious data or NULL dereference. Default retains original empty-wait behavior for exact scope separation.',
   'cost':'One O(number of wait segments) scan only after an eligible expired poll timer; pthread_once initializes and emits one mode record on first AM clock update, later calls fast-return; no per-PDU getenv/JSON/logging.',
   'mode_record':'OAI_RLC_POLL_STRATEGY {"schema":1,"enabled":true,"scope":"process_all_am","selection":"highest_wait_sn"}',
   'mode_evidence_limit':'Record confirms initialized mode before a timeout is required; it does not claim a timeout or retransmission has occurred.',
 },
 'tests':{
   'engine':'Actual current own RLC AM TX/RX state machines, PDU serialization, STATUS codec and allocation/free helpers; logging/assertion plumbing and nonfunctional time-average replaced by standalone test stubs.',
   'modes':['original unpatched','candidate OFF','candidate ON'],
   'sanitizers':['AddressSanitizer','UndefinedBehaviorSanitizer','ASan leak detection'],
   'state_fixture_cases_each_mode':402,
   'coverage':['12/18-bit modular wrap','single and many SN groups','multiple segments per SDU','wait_end after head/tail/full removal','exact node ownership and ref/free counts','retx byte accounting','forced resegmentation','positive P bit and existing POLL_SN/timer','max-retx callback once','ineligible nonstalled nonempty TX queue','window stall with existing retx','highest SDU split across wait/retx','enabled empty-wait cases'],
   'tail_loss_results':[{ 'kind':r['kind'],'mode':e['mode'],'cases':[json.loads(x) for x in e['stdout'].splitlines() if json.loads(x)['test']=='tail_loss']} for r in tests['runs'] for e in r.get('executions',[])],
   'all_passed':all(r['build_returncode']==0 and all(e['returncode']==0 and all(line.startswith('OAI_RLC_POLL_STRATEGY ') for line in e['stderr'].splitlines()) for e in r['executions']) for r in tests['runs']),
   'limitations':'Controlled RLC-only simulation uses at most 16 granted PDUs/ms and no propagation/PHY/TCP/PDCP emulator. Elapsed ms is simulated RLC time. It proves the recovery behavior exists, not that a specific production outage was caused by it.'},
 'field_evidence':{
   'reuse154_fixed155':'Observed 0.26Mbps RLC, empty new pending queue and 15–20s low throughput with linearly increasing TCP RTT are consistent with one 1500-byte SDU per effective 46ms poll expiration (0.261Mbps). Same-run wait SN/STATUS and BBR CC_INFO were not captured.',
   'software158':'No extended ProbeRTT in 298 sampled data states; five isolated gain256/256/cwnd4/inflight4 events recovered next sample. Thus no direct runtime confirmation of candidate mechanism in this observer run.',
   'software159':'Tail recurrence at584–597s: TCP cwnd4MSS, zero retransmits, RTT0.572→12.440s. PHY independent analysis finds nine1.28s windows with RLC0.25485–0.26432Mbps, newPDSCH40.6–43/s, new pending0, mostly no continuing DTX after entryburst. Separate498–501s1MSS/RTO event must not be conflated. See audit_harq_link/software159-trough-compact.json. No same-run waitSN/STATUS trace was captured.',
   'causal_status':'HYPOTHESIS_FOR_PRODUCTION_OUTAGES_WITH_REAL_SOURCE_OFFLINE_REPRODUCTION'},
 'deployment_plan_only':{
   'root':'/home/yuzhuo/fix_oran/hardware_migration_20261113',
   'protected_gnb_main_before_sha256':'2dd17347fa9bed0f712e0e82c0262f642add14399511e27fbca1b63f73bd6de9',
   'source':'ran/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c',
   'object':'ran/build-dpdkrf/openair2/LAYER2/nr_rlc/CMakeFiles/nr_rlc_core.dir/nr_rlc_entity_am.c.o',
   'archive':'ran/build-dpdkrf/openair2/LAYER2/nr_rlc/libnr_rlc.a',
   'executable':'ran/build-dpdkrf/nr-softmodem',
   'preconditions':['Parent explicit deployment decision and both radios stopped','Before hashes match and main not changed by other agents','Exclusive backup of source, object, static archive, main and their hashes/timestamps','Record current main HARQtrace defaults/runtime flags and all unrelated PHY/adapter/lower/DFT/LDPC hashes'],
   'build':'guarded_gnb_rlc_poll.py defaults read-only plan. It first rejects any pre-existing Ninja work other than the three known generator/check descriptions. For apply it records three actual Ninja commands, runs only AM object compile, RLC archive and main relink sequentially on one CPU nice10. It never invokes the recursive build or header generators. Protected PHY source/DSO/driver/reference hashes must match afterwards.',
   'validation':['Source after SHA equals reviewed candidate','Protected unrelated binaries/libs unchanged','Record new main SHA and actual process env OAI_RLC_POLL_HIGHEST_SN','First compare OFF to established current software-CFO baseline; then ON with all other flags unchanged, including HARQtrace state','Do not call throughput gain proven from one pair or imissed count alone'],
   'rollback':'RF stopped: restore the exact backed-up source/object/archive/main as one set; verify all original hashes including main2dd17347...; omit env. Merely disabling env is behavior rollback, not exact binary rollback.'},
 'maintenance_guards':{
   'helper':'guarded_gnb_rlc_poll.py',
   'metadata':'Original UID/GID/mode restored on atomic source replacement, after each build command, on failure and rollback. Backups preserve timestamps via copy2.',
   'concurrent_build':'Reject matching compiler/binutils/Ninja/CMake/Make processes with cwd at or below this BUILD, or inaccessible cwd that cannot be excluded. Never kill another process.',
   'failure':'Uploader immediately attempts strict rollback, including transport exceptions. If build still runs or rollback cannot prove identity, RF restart remains forbidden and root must resolve/rollback before RF.',
   'guard_fixture_tests':15,
   'gate_fixture_tests':37,
   'uploader_mock_tests':4,
   'gate':'verify_gnb_rlc_poll.py register_launch binding and verify_live: own registered main SHA, PID/start/cwd/argv/supervisor, actual env, FD1/2 case log inode, strict single initialized mode. This validates configuration, not execution of a timeout.',
   'uploaded_only':'rlc-poll-highest-v2-delivery contains source/helper/plan/gate. Read-only actual plan passed. No production source/binary apply performed by this report generator.'},
}
deployment_path=B/'deployment/summary.json'
if deployment_path.exists():
    report['status']='DEPLOYED_DEFAULT_OFF_CONTROLLED_RF_TRIALS_PENDING'
    report['deployment']=json.loads(deployment_path.read_text())
    report['maintenance_guards']['uploaded_only']='Candidate applied in explicitly authorized RF-off maintenance window on CPU16 nice10; exact three reviewed commands succeeded. Parent controls all subsequent RF and launcher deployment.'
(B/'audit-report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')

rows=[json.loads(x) for x in (W/'private_snapshots/software158_tcp_bbr_observer.jsonl').read_text().splitlines()]
a=[(r,t) for r in rows for t in r.get('tcp_info',[]) if t.get('bytes_sent',0)>1000000]
keys=['snd_cwnd','inflight_segments_proxy','snd_wnd','rtt_us','rto_us','backoff','probes','total_retrans','rwnd_limited_us','sndbuf_limited_us']
observer={
 'case':'software158','data_samples':len(a),
 'identity_count':len({(t['pid'],t['start_ticks'],t['inode']) for r,t in a}),
 'ranges':{k:[min(t[k] for r,t in a),max(t[k] for r,t in a)] for k in keys},
 'probe_rtt_candidates':[dict(elapsed_s=r['elapsed_s'],**{k:t[k] for k in keys},**t['cc_info']) for r,t in a if t['cc_info']['phase_proxy']=='PROBE_RTT_candidate'],
 'long_probe_rtt_seen':False,
 'high_rtt_samples':[dict(elapsed_s=r['elapsed_s'],rtt_us=t['rtt_us'],cwnd=t['snd_cwnd'],phase=t['cc_info']['phase_proxy']) for r,t in a if t['rtt_us']>200000],
 'limitations':['1Hz samples do not measure exact short phase duration or reveal all transient states','Phase inferred from BBR exported gains; mode itself not exported','Observer CPU excludes child ss CPU; observer is not zero impact','Absence of a long outage in this run does not refute a conditional tail-loss mechanism'],
}
(B/'software158-observer-summary.json').write_text(json.dumps(observer,indent=2),encoding='utf-8')
print(json.dumps({'report':str(B/'audit-report.json'),'all_tests_passed':report['tests']['all_passed'],'data_samples':len(a)}))
