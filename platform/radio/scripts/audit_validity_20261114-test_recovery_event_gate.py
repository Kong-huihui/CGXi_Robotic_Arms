"""Source-defined event and byte-boundary fixtures, plus read-only 198 replay."""
from pathlib import Path
import copy
import hashlib
import json
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import recovery_probe as p

REQ=b'\x1b[0m\x1b[93m[NR_PHY] Starting re-sync detection for target Nid_cell 0\r\n'
SYNC=b'[PHY]    Got synch: hw_slot_offset 36, carrier off -422 Hz\n'
ALIGN=b'[PHY]    Resynchronizing RX by 1101472 samples\n'
FALLBACK=b'[NR_RRC] [UE 0] Recived RRCSetup in response to RRCReestablishment request\n'
PBCH=b'[PHY]    Frame 996, slot 0, SSB Index 0. Error decoding PBCH!\n'
XML=b'<RRCReestablishment>\n<RRCSetup>\n<criticalExtensions><rrcReestablishment/></criticalExtensions>\n'
ID={'pid':17,'start_ticks':100,'boot_id':'fixture-boot','executable':'/owned/nr-uesoftmodem','exe_sha256':'a'*64,'log_identity':[1,2]}
tests=[]
def check(name,fn,want=True):
    try:
        value=fn();accepted=value['state_verified'] if isinstance(value,dict) and 'state_verified' in value else bool(value)
    except (AssertionError,ValueError,KeyError):accepted=False
    tests.append({'test':name,'expected_accept':want,'actual_accept':accepted,'passed':want==accepted})

def state(raw,start):
    parsed=p.parse_recovery_events(raw,start)
    return {'identity':copy.deepcopy(ID),'log_from_offset':start,'log_offset':parsed['parsed_to_byte'],
            'log_complete':True,**parsed}

def fixture(outage=REQ+PBCH+XML,after=SYNC+ALIGN+FALLBACK):
    start=100
    s1=state(outage,start);s2=state(after,s1['log_offset'])
    return {'before':{'identity':copy.deepcopy(ID),'log_offset':start},'before_restart':s1,
            'observations':[s1],'after':s2,'before_probe':{'received':2},'outage_probe':{'received':0},
            'actual_off_seconds':30,'recovery_probes':[{'received':0},{'received':2}],
            'receiver':{'full_window':True,'error':None,'receiver_mbps':71.98}}

check('same_cell_resync_without_SYNC_REQ_or_T310',lambda:p.verify_recovery_evidence(fixture(),ID,30))
proof=p.verify_recovery_evidence(fixture(),ID,30)
check('fallback_explicitly_does_not_claim_context_retention',lambda:proof['rrc_context_preserved'] is False and 'new RRCSetup' in proof['recovery_kind'])
check('XML_names_are_not_runtime_events',lambda:sum(p.parse_recovery_events(XML)['event_counts'].values())==0)
check('real_PBCH_error_is_counted',lambda:p.parse_recovery_events(PBCH)['event_counts']['pbch_error']==1)
check('real_PBCH_error_case_insensitive',lambda:p.parse_recovery_events(PBCH.replace(b'Error',b'ERROR').replace(b'PBCH',b'pbch'))['event_counts']['pbch_error']==1)
check('real_T310_optional_is_counted',lambda:p.parse_recovery_events(b'[NR_RRC] [UE 0] Timer T310 expired\n')['event_counts']['t310']==1)
check('request_message_from_wrong_component_rejected',lambda:p.parse_recovery_events(REQ.replace(b'NR_PHY',b'ASN1'))['event_counts']['resync_detection']==0)
prefix='旧记录\n'.encode();parsed=p.parse_recovery_events(prefix+REQ,500)
check('byte_offsets_use_original_UTF8_and_ANSI_bytes',lambda:parsed['events'][0]['from_byte']==500+len(prefix) and parsed['events'][0]['to_byte']==500+len(prefix+REQ))
partial=p.parse_recovery_events(REQ[:-2],100)
check('partial_line_not_counted_or_consumed',lambda:partial['event_counts']['resync_detection']==0 and partial['parsed_to_byte']==100)
check('re_read_completed_partial_line_once',lambda:p.parse_recovery_events(REQ,partial['parsed_to_byte'])['event_counts']['resync_detection']==1)
bare_cr=b'progress 1\rprogress 2\n'
bare=p.parse_recovery_events(bare_cr+REQ+SYNC[:-3],700)
check('bare_CR_progress_does_not_skip_following_LF_event',lambda:
      bare['event_counts']['resync_detection']==1 and bare['events'][0]['from_byte']==700+len(bare_cr) and
      bare['parsed_to_byte']==700+len(bare_cr+REQ) and bare['event_counts']['sync_success']==0)
check('unknown_target_PCI_not_accepted',lambda:p.verify_recovery_evidence(fixture(outage=REQ.replace(b'cell 0',b'cell 1')),ID,30),False)
check('only_ping_and_XML_not_accepted',lambda:p.verify_recovery_evidence(fixture(outage=XML,after=XML),ID,30),False)
check('no_RX_realignment_not_accepted',lambda:p.verify_recovery_evidence(fixture(after=SYNC+FALLBACK),ID,30),False)
check('no_RRC_fallback_not_accepted',lambda:p.verify_recovery_evidence(fixture(after=SYNC+ALIGN+XML),ID,30),False)
check('RRCResume_is_not_reestablishment_fallback',lambda:p.verify_recovery_evidence(fixture(after=SYNC+ALIGN+FALLBACK.replace(b'RRCReestablishment',b'RRCResume')),ID,30),False)
check('wrong_UE_fallback_not_accepted',lambda:p.verify_recovery_evidence(fixture(after=SYNC+ALIGN+FALLBACK.replace(b'UE 0',b'UE 1')),ID,30),False)
check('out_of_order_fallback_not_accepted',lambda:p.verify_recovery_evidence(fixture(after=FALLBACK+ALIGN+SYNC),ID,30),False)
check('pre_restart_sync_cannot_satisfy_post_restart_gate',lambda:p.verify_recovery_evidence(fixture(outage=REQ+SYNC+ALIGN,after=FALLBACK),ID,30),False)
check('truncated_fallback_not_accepted',lambda:p.verify_recovery_evidence(fixture(after=SYNC+ALIGN+FALLBACK[:-4]),ID,30),False)
for name,edit in [
    ('PID_changed',lambda r:r['after']['identity'].__setitem__('pid',18)),
    ('same_PID_reused_start_changed',lambda r:r['after']['identity'].__setitem__('start_ticks',200)),
    ('boot_changed',lambda r:r['after']['identity'].__setitem__('boot_id','new-boot')),
    ('log_inode_changed',lambda r:r['after']['identity'].__setitem__('log_identity',[1,3])),
    ('before_user_plane_missing',lambda r:r['before_probe'].__setitem__('received',0)),
    ('outage_not_observed',lambda r:r['outage_probe'].__setitem__('received',2)),
    ('outage_too_short',lambda r:r.__setitem__('actual_off_seconds',29)),
    ('post_ping_missing',lambda r:r['recovery_probes'][-1].__setitem__('received',0)),
    ('partial_TCP_window',lambda r:r['receiver'].__setitem__('full_window',False)),
    ('TCP_error',lambda r:r['receiver'].__setitem__('error','lost session')),
    ('missing_restart_boundary',lambda r:r.pop('before_restart')),
    ('byte_gap',lambda r:r['after'].__setitem__('log_from_offset',r['after']['log_from_offset']+1)),
    ('byte_overlap',lambda r:r['after'].__setitem__('log_from_offset',99)),
    ('stale_event_before_cycle',lambda r:r['observations'][0]['events'][0].__setitem__('from_byte',1)),
    ('truncated_evidence_chunk',lambda r:r['after'].__setitem__('log_complete',False)),
    ('event_limit_overflow',lambda r:r['after'].__setitem__('event_limit_exceeded',True)),
    ('old_event_schema',lambda r:r['after'].__setitem__('event_schema',1)),
    ('fatal_reported',lambda r:r['after']['event_counts'].__setitem__('fatal',1)),
]:
    row=fixture();edit(row);check('gate_reject_'+name,lambda row=row:p.verify_recovery_evidence(row,ID,30),False)

# Replay only the historical recorded measurement byte window. Do not rewrite
# its result: fresh security/PDCP gates did not execute in that failed trial.
original=ROOT/'evidence/recovery198-recovery/result.json'
original_sha=hashlib.sha256(original.read_bytes()).hexdigest()
history=json.loads(original.read_text());row=history['cycles'][0]
logpath=ROOT/'private_snapshots/recent/recovery198/ue/radio.log'
a,z=row['before']['log_offset'],row['after']['log_offset']
raw=logpath.read_bytes()[a:z];replay=p.parse_recovery_events(raw,a)
chain=p.find_recovery_chain(replay['events'],a,a)
check('198_actual_resync_execution_detected',lambda:replay['event_counts']['resync_detection']==126)
check('198_XML_false_positive_removed',lambda:replay['event_counts']['reestablishment']==1)
check('198_PBCH_failures_corrected',lambda:replay['event_counts']['pbch_error']==127)
check('198_actual_ordered_event_chain_detected',lambda:chain is not None)
check('198_canonical_failure_preserved',lambda:not history['passed'] and hashlib.sha256(original.read_bytes()).hexdigest()==original_sha)

# Ensure unchanged fresh security/DRB mechanisms are still present after chain.
source=(ROOT/'recovery_probe.py').read_text()
check('fresh_security_and_PDCP_gate_remain',lambda:
      "row['security_after_recovery']['state_verified']" in source and
      "row['pdcp_after_recovery']['state_verified']" in source and
      source.count("'offset':row['before']['log_offset']")>=3)
compile(p.STATE,'<remote-state>','exec')
result={'helper_sha256':hashlib.sha256((ROOT/'recovery_probe.py').read_bytes()).hexdigest(),
        'tests':tests,'passed':sum(x['passed'] for x in tests),'total':len(tests),
        'failures':[x for x in tests if not x['passed']],
        'historical198_readonly_replay':{'original_failed_result_sha256':original_sha,
          'radio_log_sha256':hashlib.sha256(logpath.read_bytes()).hexdigest(),
          'from_byte':a,'to_byte':z,'corrected_event_counts':replay['event_counts'],'ordered_chain':chain,
          'acceptance_reclassified':False,
          'limitation':'198 had no new pre-restart byte-fence field and did not execute final security/PDCP gates. This replay proves parser coverage only; the canonical failed result remains failed.'}}
(Path(__file__).parent/'recovery-event-gate-tests.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:result[k] for k in ('helper_sha256','passed','total','failures')},indent=2))
assert result['passed']==result['total']
