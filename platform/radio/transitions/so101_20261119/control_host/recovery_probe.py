"""Controlled gNB outages; never restart the UE to manufacture recovery.

Called inside run_controlled_case's pre-authenticated SSH connections. All
process signals are bound to a case directory and recorded process start time.
This tests gNB service loss/restart, not antenna removal or RF conformance.
"""
import json
from pathlib import Path
import re
import shlex
import time

ROOTS = {'gnb': '/home/yuzhuo/fix_oran/hardware_migration_20261113',
         'ue': '/home/kong/fix_oran/hardware_migration_20261113'}


def remote(run, role, body, values, timeout=20):
    prefix = 'import json\nv=json.loads(' + repr(json.dumps(values)) + ')\n'
    result = run(role, 'sudo -n python3 -c ' + shlex.quote(prefix + body), timeout)
    if result.get('exit') != 0:
        raise RuntimeError({'operation': 'recovery_probe', 'role': role, 'result': result})
    return json.loads(result['stdout'])


# This same pure parser runs locally in fixtures and remotely inside STATE.
# Offsets always refer to original log bytes, before ANSI/newline normalization.
EVENT_PARSER = r'''
import re

def parse_recovery_events(raw, from_byte=0):
    patterns={
      't310':r'^\[NR_RRC\]\s+\[UE \d+\] Timer T310 expired\s*$',
      'idle':r'^\[NR_RRC\].*\bgoing to IDLE\s*$',
      'sync_request':r'^\[(?:NR_PHY|PHY)\]\s+(?:\[UE \d+\]\s+)?SYNC REQ: (?:cell selection keeps|RF frequency change:|SSB location changed:).*$',
      'resync_detection':r'^\[NR_PHY\]\s+Starting re-sync detection for target Nid_cell (?P<pci>\d+)\s*$',
      'sync_success':r'^\[PHY\]\s+Got synch: hw_slot_offset (?P<hw_slot_offset>-?\d+), carrier off (?P<carrier_offset_hz>-?\d+) Hz\s*$',
      'rx_resynchronization':r'^\[PHY\]\s+Resynchronizing RX by (?P<samples>-?\d+) samples\s*$',
      'rrc_fallback_setup':r'^\[NR_RRC\]\s+\[UE (?P<ue_id>\d+)\] Recived RRCSetup in response to RRCReestablishment request\s*$',
      'reestablishment':r'^\[NR_RRC\]\s+(?:\[UE \d+\] Recived RRCSetup in response to RRCReestablishment request|(?:\[RAPROC\]\s+)?Logical Channel (?:UL|DL)-DCCH \(SRB1\), (?:Generating RRCReestablishmentComplete.*|Received RRCReestablishment))\s*$',
      'rrc_setup':r'^\[NR_RRC\]\s+(?:\[UE \d+\] Recived RRCSetup in response to RRCReestablishment request|\[UE\d+\]\[RAPROC\] Logical Channel DL-CCCH \(SRB0\), Received NR_RRCSetup)\s*$',
      'rrc_reconfiguration':r'^\[NR_RRC\]\s+(?:RRCReconfiguration includes radio Bearer Configuration|.*Logical Channel DL-DCCH \(SRB1\), Received RRCReconfiguration)\s*$',
      'pdu_accept':r'^\[NAS\]\s+.*PDU [Ss]ession.*[Aa]ccept.*$',
      'pbch_error':r'^\[PHY\]\s+Frame \d+, slot \d+, SSB Index \d+\. Error decoding PBCH!\s*$',
      'fatal':r'Assertion .*failed|ack_state_timeout|Enqueue.*failed|write queue.*full',
    }
    compiled={k:re.compile(v,re.I if k=='pbch_error' else 0) for k,v in patterns.items()}
    counts={k:0 for k in patterns}; events=[]; position=from_byte; overflow=False
    retained={'sync_request','resync_detection','sync_success','rx_resynchronization','rrc_fallback_setup','t310','fatal'}
    # Only LF completes a record. Bare CR can occur inside progress output and
    # must not silently stop parsing while STATE advances past the same bytes.
    for body in raw.split(b'\n')[:-1]:
        raw_line=body+b'\n'
        end=position+len(raw_line)
        line=re.sub(r'\x1b\[[0-9;]*m','',raw_line.decode(errors='replace')).strip()
        for kind,pattern in compiled.items():
            match=pattern.search(line) if kind=='fatal' else pattern.fullmatch(line)
            if not match:continue
            counts[kind]+=1
            if kind in retained:
                if len(events)>=4096:overflow=True;continue
                events.append({'kind':kind,'from_byte':position,'to_byte':end,
                               'values':{k:int(value) for k,value in match.groupdict().items()}})
        position=end
    return {'event_schema':2,'event_counts':counts,'events':events,
            'event_limit_exceeded':overflow,'parsed_to_byte':position}
'''
exec(EVENT_PARSER)


def find_recovery_chain(events, cycle_from_byte, restart_from_byte):
    """Find same-cell re-sync execution followed by a new RRCSetup fallback."""
    events=sorted(events,key=lambda row:(row['from_byte'],row['to_byte']))
    for fallback in events:
        if fallback['kind']!='rrc_fallback_setup' or fallback['from_byte']<restart_from_byte:
            continue
        if fallback['values'].get('ue_id')!=0:continue
        aligns=[e for e in events if e['kind']=='rx_resynchronization' and
                restart_from_byte<=e['from_byte'] and e['to_byte']<=fallback['from_byte']]
        for align in reversed(aligns):
            successes=[e for e in events if e['kind']=='sync_success' and
                       restart_from_byte<=e['from_byte'] and e['to_byte']<=align['from_byte']]
            for success in reversed(successes):
                requests=[e for e in events if e['kind']=='resync_detection' and
                          e['values'].get('pci')==0 and cycle_from_byte<=e['from_byte'] and
                          e['to_byte']<=success['from_byte']]
                if requests:
                    return {'request_and_execution_start':requests[-1],'synchronization_success':success,
                            'rx_realignment':align,'received_rrc_setup_fallback':fallback}
    return None


def verify_recovery_evidence(row, identity, expected_outage_seconds):
    """Pure proof gate, independent of fresh hardware/security/DRB gates below."""
    errors=[]; before=row['before']; after=row['after']
    observations=row['observations']+[after]
    if before['identity']!=identity or any(s['identity']!=identity for s in observations):
        errors.append('UE PID/start/boot/executable/log identity changed')
    if row['before_probe'].get('received')!=2 or row['outage_probe'].get('received')!=0:
        errors.append('Controlled user-plane loss was not demonstrated')
    if row.get('actual_off_seconds',0)<expected_outage_seconds:
        errors.append('Requested gNB outage duration was not completed')
    if not row.get('recovery_probes') or row['recovery_probes'][-1].get('received')!=2:
        errors.append('Recovered user plane was not demonstrated')
    receiver=row.get('receiver',{})
    if not receiver.get('full_window') or receiver.get('error') or receiver.get('receiver_mbps',0)<=0:
        errors.append('Full post-outage receiver measurement is missing')
    cursor=before['log_offset']; events=[]
    for state in observations:
        if state.get('event_schema')!=2 or state.get('event_limit_exceeded') or not state.get('log_complete'):
            errors.append('Recovery event evidence is incomplete or has an unsupported schema')
        if state.get('log_from_offset')!=cursor or state['log_offset']<cursor:
            errors.append('Recovery log byte ranges overlap, skip data or move backwards')
        for event in state.get('events',[]):
            if not cursor<=event['from_byte']<event['to_byte']<=state['log_offset']:
                errors.append('Recovery event is outside its current byte range')
            events.append(event)
        cursor=state['log_offset']
    restart=row.get('before_restart')
    if not restart or restart not in row['observations'] or restart['identity']!=identity:
        errors.append('A same-process pre-restart log boundary is required')
        restart_offset=after['log_offset']
    else:
        restart_offset=restart['log_offset']
    chain=find_recovery_chain(events,before['log_offset'],restart_offset)
    if not chain:
        errors.append('Missing ordered fresh same-cell resync, RX realignment and fallback RRCSetup evidence')
    if any(s['event_counts'].get('fatal',0) for s in observations):
        errors.append('Fatal UE event observed during recovery')
    return {'state_verified':not errors,'errors':errors,'event_schema':2,'chain':chain,
            'from_byte':before['log_offset'],'restart_from_byte':restart_offset,'to_byte':after['log_offset'],
            'same_ue_process':not any(s['identity']!=identity for s in [before]+observations),
            'recovery_kind':'same-process resynchronization followed by new RRCSetup fallback',
            'rrc_context_preserved':False,'t310_expiry_required':False,
            'scope':'gNB service outage/restart and same UE process recovery. Fresh security and DRB configuration must still pass separately; retained RRC context is not claimed.'}


STATE = EVENT_PARSER + r'''
from pathlib import Path
import hashlib, os, re, time
root=Path(v['root']); work=root/'private'/v['case']
assert work.resolve()==work and not work.is_symlink()
m=json.loads((work/'manifest.json').read_text())
pid=int((work/'radio.pid').read_text()); p=Path('/proc')/str(pid)
ticks=lambda:int((p/'stat').read_text().rsplit(')',1)[1].split()[19])
start=ticks(); exe=(p/'exe').resolve()
assert (p/'cwd').resolve()==work
assert str(exe)==m['command'][3]
assert (p/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')==[x.encode() for x in m['command'][3:]]
log=work/'radio.log'; info=log.stat()
assert not log.is_symlink()
for fd in ('1','2'):
    s=(p/'fd'/fd).stat(); assert (s.st_dev,s.st_ino)==(info.st_dev,info.st_ino)
identity={'pid':pid,'start_ticks':start,'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
          'executable':str(exe),'exe_sha256':m['files'][str(exe)],'log_identity':[info.st_dev,info.st_ino]}
if v.get('identity'):
    assert identity==v['identity'], 'UE identity changed: automatic recovery may not be claimed'
else:
    assert hashlib.sha256(exe.read_bytes()).hexdigest()==identity['exe_sha256']
offset=v.get('offset',info.st_size)
assert 0<=offset<=info.st_size
with log.open('rb') as f:
    f.seek(offset); raw=f.read(min(info.st_size-offset,16*1024*1024))
assert len(raw)==min(info.st_size-offset,16*1024*1024)
complete=raw.rfind(b'\n')+1
raw=raw[:complete]; end=offset+complete
text=raw.decode(errors='replace')
parsed=parse_recovery_events(raw,offset)
assert parsed['parsed_to_byte']==end, 'Recovery parser did not consume its complete byte range'
frequencies=[list(map(int,x)) for x in re.findall(r'RF frequency change: dl\s*(\d+)\s*->\s*(\d+)\s*Hz',text)]
memory={key:int(value) for key,value in re.findall(r'^(VmRSS|VmHWM|Threads):\s*(\d+)',(p/'status').read_text(),re.M)}
assert ticks()==start
print(json.dumps({'identity':identity,'log_from_offset':offset,'log_offset':end,'log_size_observed':info.st_size,
 'log_complete':info.st_size-offset<=16*1024*1024,**parsed,'frequency_changes_hz':frequencies,
 'memory_kib_and_threads':memory,'remote_unix':time.time()}))
'''


STOP = r'''
from pathlib import Path
import os, signal, time
root=Path(v['root']); work=root/'private'/v['case']
assert work.resolve()==work
def verify_case_radio_absent():
    radio=work/'radio.pid'
    if not radio.exists():
        assert (work/'session.json').is_file()
        assert json.loads((work/'session.json').read_text()).get('exit') is None
        return
    rp=Path('/proc')/radio.read_text().strip()
    if rp.exists():
        # A re-used PID is not killed, and a remaining radio is not called clean.
        cmd=(rp/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')
        m=json.loads((work/'manifest.json').read_text())
        expected=[x.encode() for x in m['command'][3:]]
        assert cmd!=expected or (rp/'cwd').resolve()!=work, 'Owned radio remains after supervisor exit'
pid=int((work/'supervisor.pid').read_text()); p=Path('/proc')/str(pid)
if not p.exists():
    assert (work/'session.json').is_file()
    verify_case_radio_absent()
    print(json.dumps({'already_exited':True,'case':v['case']})); raise SystemExit
args=[x.decode() for x in (p/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')]
assert args[1:4]==[str(root/'scripts/radio_session.py'),'gnb',v['case']], args[:4]
ticks=int((p/'stat').read_text().rsplit(')',1)[1].split()[19])
os.kill(pid,signal.SIGTERM)
deadline=time.monotonic()+25
while p.exists() and time.monotonic()<deadline:
    assert int((p/'stat').read_text().rsplit(')',1)[1].split()[19])==ticks
    time.sleep(.2)
assert not p.exists(), 'Owned gNB supervisor failed to stop'
assert (work/'session.json').is_file()
verify_case_radio_absent()
for proc in Path('/proc').iterdir():
    if not proc.name.isdigit(): continue
    try:
        assert (proc/'comm').read_text().strip() not in ('nr-softmodem','nr-uesoftmodem'), 'Another radio is present'
    except (FileNotFoundError,ProcessLookupError): pass
print(json.dumps({'case':v['case'],'supervisor_argv':args,'supervisor_start_ticks':ticks,
 'stopped_unix':time.time(),'session':json.loads((work/'session.json').read_text())}))
'''


START = r'''
from pathlib import Path
import subprocess, time
root=Path(v['root']); work=root/'private'/v['case']
assert not work.exists()
args=v['supervisor_argv']
assert args[1:4]==[str(root/'scripts/radio_session.py'),'gnb',v['old_case']]
assert args.count('--seconds')==1
args[3]=v['case']; args[args.index('--seconds')+1]=str(v['seconds'])
for proc in Path('/proc').iterdir():
    if not proc.name.isdigit(): continue
    try:
        assert (proc/'comm').read_text().strip() not in ('nr-softmodem','nr-uesoftmodem')
    except (FileNotFoundError,ProcessLookupError): pass
with (root/'private'/(v['case']+'-launch.log')).open('xb') as out:
    p=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
print(json.dumps({'case':v['case'],'launcher_pid':p.pid,'launch_unix':time.time(),'supervisor_argv':args}))
'''

PDCP_EPOCH = r'''
from pathlib import Path
import hashlib,os,sys
root=Path(v['root']); work=root/'private'/v['case']; log=work/'radio.log'
m=json.loads((work/'manifest.json').read_text())
helper=root/'scripts/pdcp_reordering_config.py'
assert hashlib.sha256(helper.read_bytes()).hexdigest()==m['pdcp_verification']['helper_sha256']
sys.path.insert(0,str(root/'scripts'))
from pdcp_reordering_config import verify_ue_pdcp_reordering
with log.open('rb') as f:
    st=os.fstat(f.fileno())
    assert [st.st_dev,st.st_ino]==v['log_identity']
    assert 0<=v['offset']<=st.st_size
    f.seek(v['offset']); text=f.read(st.st_size-v['offset']).decode(errors='replace')
result=verify_ue_pdcp_reordering(text,v['expected_ms'])
result.update(scope='Fresh received DRB configuration after this outage; old log is excluded',
              from_byte=v['offset'],to_byte=st.st_size)
print(json.dumps(result))
'''

SECURITY_EPOCH = r'''
from pathlib import Path
import hashlib,sys
root=Path(v['root']); work=root/'private'/v['case']
m=json.loads((work/'manifest.json').read_text())
helper=root/'scripts/ue_security_observation.py'
assert hashlib.sha256(helper.read_bytes()).hexdigest()==m['files'][str(helper)]
sys.path.insert(0,str(root/'scripts'))
from ue_security_observation import observe_security_file
result=observe_security_file(work/'radio.log',since_byte=v['offset'],expected_identity=tuple(v['log_identity']))
print(json.dumps(result))
'''

SYNC_GAIN_EPOCH = r'''
from pathlib import Path
import hashlib,os,sys
root=Path(v['root']); work=root/'private'/v['case']; log=work/'radio.log'
m=json.loads((work/'manifest.json').read_text());helper=root/'scripts/ue_sync_iq_gain.py'
assert any(m['experiment_options'].get(k) for k in ('ue_sync_iq_gain2','ue_sync_iq_gain4'))
assert hashlib.sha256(helper.read_bytes()).hexdigest()==m['ue_sync_iq_gain']['helper_sha256']
sys.path.insert(0,str(root/'scripts'))
from ue_sync_iq_gain import verify_log
with log.open('rb') as f:
 st=os.fstat(f.fileno());assert [st.st_dev,st.st_ino]==v['log_identity']
 assert 0<=v['offset']<=st.st_size
 f.seek(v['offset']);text=f.read(st.st_size-v['offset']).decode(errors='replace')
result=verify_log(text,gain=m['ue_sync_iq_gain'].get('gain',2))
result.update(from_byte=v['offset'],to_byte=st.st_size,scope='Fresh synchronization-copy operations after this outage; pre-outage log excluded')
print(json.dumps(result))
'''

UL_CONFIG_EPOCH = r'''
from pathlib import Path
import hashlib,os,sys
root=Path(v['root']);work=root/'private'/v['case'];log=work/'radio.log'
m=json.loads((work/'manifest.json').read_text())
sys.path.insert(0,str(root/'scripts'))
from ul_mcs_table_guard import ue_rrc
helper=root/'scripts/ul_mcs_table_guard.py'
assert hashlib.sha256(helper.read_bytes()).hexdigest()==m['ul_mcs_table']['helper_sha256']
with log.open('rb') as f:
 st=os.fstat(f.fileno());assert [st.st_dev,st.st_ino]==v['log_identity']
 raw=f.read(st.st_size);assert 0<=v['offset']<len(raw)
fresh=raw[v['offset']:]
result={'received_ul_after_outage':ue_rrc(fresh),'from_byte':v['offset'],'to_byte':len(raw),
        'fresh_bytes_sha256':hashlib.sha256(fresh).hexdigest()}
if 'tdd_profile' in m:
 from nr_tdd_profile import verify_received
 result['tdd_retained_or_received']=verify_received(raw,m['tdd_profile'])
 result['fresh_tdd_present']=b'<tdd-UL-DL-ConfigurationCommon>' in fresh
 result['tdd_scope']='All received common patterns remain identical; same-cell recovery may retain SIB1 rather than receive it again'
print(json.dumps(result))
'''

GNB_TDD_AFTER_RESTART = r'''
from pathlib import Path
import hashlib,sys
root=Path(v['root']);work=root/'private'/v['case'];m=json.loads((work/'manifest.json').read_text())
sys.path.insert(0,str(root/'scripts'))
from nr_tdd_profile import binding,field
expected=binding(v['profile']);assert m['tdd_profile']==expected
cfg=work/'run.conf';assert m['command'][m['command'].index('-O')+1]==str(cfg)
assert hashlib.sha256(cfg.read_bytes()).hexdigest()==m['files'][str(cfg)]
for key,value in {'dl_UL_TransmissionPeriodicity':6,'nrofDownlinkSlots':expected['downlink_slots'],
 'nrofUplinkSlots':expected['uplink_slots'],'nrofDownlinkSymbols':expected['special_downlink_symbols'],
 'nrofUplinkSymbols':expected['special_uplink_symbols']}.items():
 assert field(cfg.read_text(),key)==value
print(json.dumps({'verified':True,'case':v['case'],'profile':expected,'config_sha256':m['files'][str(cfg)]}))
'''


def stop_gnb(run, case):
    return remote(run, 'gnb', STOP, {'root': ROOTS['gnb'], 'case': case}, 35)


def probe(run):
    # The exact interface is selected even if management routes are available.
    result = run('ue', 'ping -n -I oaitun_ue1 -c 2 -W 1 -w 3 10.45.0.1', 6)
    parsed = re.search(r'(\d+) packets transmitted, (\d+) received', result.get('stdout', ''))
    return {'local_unix': time.time(), 'exit': result.get('exit'),
            'transmitted': int(parsed[1]) if parsed else None,
            'received': int(parsed[2]) if parsed else None}


def run_cycles(run, invoke, case, cycles, outage_seconds, profiles, extra_gnb_cases, outcome):
    assert 1 <= cycles <= 3 and 10 <= outage_seconds <= 60
    path = Path('evidence') / (case + '-recovery')
    path.mkdir(parents=True, exist_ok=False)
    proof = {'case': case, 'scope': 'gNB service outage and restart with unchanged UE process',
             'cycles_requested': cycles, 'outage_seconds': outage_seconds, 'cycles': [],
             'passed': False, 'started_unix': time.time()}
    def save():
        (path/'result.json').write_text(json.dumps(proof, indent=2)+'\n', encoding='utf-8')
    save()
    binding = {'root': ROOTS['ue'], 'case': case}
    initial = remote(run, 'ue', STATE, binding)
    proof['ue_identity'] = initial['identity']
    binding.update(identity=initial['identity'], offset=initial['log_offset'])
    current = case
    def state():
        value = remote(run, 'ue', STATE, binding)
        binding['offset'] = value['log_offset']
        assert value['log_complete'], 'Incremental recovery evidence overflow'
        assert not value['event_limit_exceeded'], 'Incremental recovery event limit exceeded'
        assert not value['event_counts']['fatal'], 'UE reported fatal event'
        return value
    try:
        for index in range(cycles):
            row = {'index': index+1, 'old_gnb_case': current, 'observations': []}
            proof['cycles'].append(row); save()
            row['before_probe'] = probe(run)
            assert row['before_probe']['received'] == 2, 'Initial RF user plane unavailable'
            row['before'] = state()
            row['stop'] = stop_gnb(run, current); save()
            outage_started = time.monotonic()
            row['outage_probe'] = probe(run)
            assert row['outage_probe']['received'] == 0, 'User-plane outage was not demonstrated'
            while time.monotonic()-outage_started < outage_seconds:
                row['observations'].append(state()); save()
                time.sleep(min(3, max(0, outage_seconds-(time.monotonic()-outage_started))))
            row['actual_off_seconds'] = time.monotonic()-outage_started
            # A byte boundary while the gNB is still stopped excludes pre-outage
            # successes from the evidence accepted after this restart.
            row['before_restart'] = state()
            row['observations'].append(row['before_restart']); save()
            new_case = case + '-g' + str(index+1)
            extra_gnb_cases.append(new_case)  # cleanup includes partial launches
            restart_local_started=time.monotonic()
            row['start'] = remote(run, 'gnb', START,
                 {'root': ROOTS['gnb'], 'case': new_case, 'old_case': current,
                  'supervisor_argv': row['stop']['supervisor_argv'], 'seconds': 6900})
            current = new_case
            deadline = time.monotonic()+180
            while time.monotonic() < deadline:
                row['observations'].append(state())
                reply = probe(run)
                row.setdefault('recovery_probes', []).append(reply); save()
                if reply['received'] == 2:
                    break
                time.sleep(2)
            else:
                raise RuntimeError('UE did not recover user plane within180 seconds')
            row['recovery_wall_seconds'] = time.monotonic()-restart_local_started
            for profile in profiles:
                if profile.startswith('ue'): continue
                helper = 'pollrr' if profile == 'gnbpollrr' else profile
                result = run('gnb', f'sudo -n python3 {ROOTS["gnb"]}/scripts/owned_thread_tuning.py gnb {current} apply --profile {helper}', 20)
                assert result.get('exit') == 0, result
            # Replayed supervisor argv retains each explicit resource/estimator option.
            # Validate each new generation before its recovery TCP measurement.
            original_args=row['stop']['supervisor_argv']
            if '--gnb-ul-outcome-diag' in original_args:
                checked=run('gnb',f'sudo -n python3 {ROOTS["gnb"]}/scripts/gnb_ul_outcome_diag.py {current}',25)
                assert checked.get('exit')==0,checked
                row['ul_outcome_after_recovery']=json.loads(checked['stdout'])
                diag=row['ul_outcome_after_recovery']
                assert diag.get('state_verified') is True and diag.get('case')==current,diag
                if '--gnb-chest-freq' in original_args:
                    expected=int(original_args[original_args.index('--gnb-chest-freq')+1])
                    estimator=diag.get('channel_estimator_verification',{})
                    assert estimator.get('state_verified') is True and estimator.get('observed_native_argument')==expected,diag
                if '--gnb-ldpc-iterations' in original_args:
                    expected=int(original_args[original_args.index('--gnb-ldpc-iterations')+1])
                    decoder=diag.get('ldpc_iteration_verification',{})
                    assert decoder.get('state_verified') is True and decoder.get('requested')==expected and decoder.get('observed_config',{}).get('max_ldpc_iterations')==expected,diag
                if '--ul-bler-target-lower' in original_args:
                    expected=float(original_args[original_args.index('--ul-bler-target-lower')+1])
                    adaptation=diag.get('ul_bler_target_verification',{})
                    observed=adaptation.get('observed_config',{})
                    assert adaptation.get('state_verified') is True and adaptation.get('requested')==expected and observed.get('case')==current,diag
                    assert observed.get('effective_config')=={'ul_bler_target_lower':expected,'ul_bler_target_upper':0.15,'ul_min_mcs':0,'ul_max_mcs':28,'ul_harq_round_max':4},diag
            # Each post-outage measurement is kept separately, including failures.
            measurement = case+'-recovery'+str(index+1)+'-tcp'
            invoke('measure_throughput.py', [measurement, '--seconds', '20', '--streams', '1',
                   '--congestion', 'bbr', '--direction', 'dl', '--radio-session', case,
                   '--gnb-radio-session', current])
            measured = json.loads((Path('evidence')/measurement/'result.json').read_text(encoding='utf-8'))
            row['receiver'] = {k: measured.get(k) for k in ('full_window','error','receiver_mbps','receiver','ue_route','gnb_route')}
            assert measured.get('full_window') and not measured.get('error') and measured.get('receiver_mbps', 0)>0
            row['after'] = state()
            observed = row['observations']+[row['after']]
            row['loss_events'] = {k: sum(s['event_counts'][k] for s in observed) for k in initial['event_counts']}
            # Same-frequency/target-PCI re-sync executes without a SYNC REQ log.
            # Accept only source-defined events in this cycle's fresh byte range,
            # and describe RRCSetup fallback as a new context, not reestablishment
            # preserving the old one. Security/PDCP epoch gates remain mandatory.
            row['resynchronization_evidence']=verify_recovery_evidence(row,initial['identity'],outage_seconds)
            assert row['resynchronization_evidence']['state_verified'],row['resynchronization_evidence']
            checked=run('ue', f'sudo -n python3 {ROOTS["ue"]}/scripts/verify_ue_control.py {case}', 25)
            assert checked.get('exit')==0, checked
            row['hardware_after_recovery']=json.loads(checked['stdout'])
            assert row['hardware_after_recovery']['state_verified']
            if 'sync_private_iq_gain_verification' in row['hardware_after_recovery']:
                row['sync_gain_after_recovery']=remote(run,'ue',SYNC_GAIN_EPOCH,
                    {'root':ROOTS['ue'],'case':case,'offset':row['before']['log_offset'],
                     'log_identity':initial['identity']['log_identity']},25)
                assert row['sync_gain_after_recovery']['state_verified'],row['sync_gain_after_recovery']
            row['gnb_after']=remote(run,'gnb',STATE,{'root':ROOTS['gnb'],'case':current})
            original_args=row['stop']['supervisor_argv']
            if '--verify-gnb-rx-burst' in original_args:
                limit=int(original_args[original_args.index('--rx-burst-limit')+1])
                assert limit in (8,16,32,64)
                checked=run('gnb',f'sudo -n python3 {ROOTS["gnb"]}/scripts/verify_gnb_rx_burst.py {current} --limit {limit}',25)
                assert checked.get('exit')==0,checked
                row['rx_burst_after_recovery']=json.loads(checked['stdout'])
                burst=row['rx_burst_after_recovery']
                pending=(limit!=64 and burst.get('status')=='pending_final_init'
                         and burst.get('final_verification_required') is True and burst.get('live_binding_verified') is True)
                assert burst.get('limit')==limit and (burst.get('verified') is True or pending),burst
            if '--gnb-rlc-poll-stage' in original_args:
                checked=run('gnb',f'sudo -n python3 {ROOTS["gnb"]}/scripts/verify_gnb_rlc_poll.py {current}',25)
                assert checked.get('exit')==0,checked
                row['rlc_after_recovery']=json.loads(checked['stdout'])
                assert row['rlc_after_recovery']['state_verified']
            if '--pdcp-reordering-ms' in original_args:
                ms=int(original_args[original_args.index('--pdcp-reordering-ms')+1])
                assert ms in (100,200)
                row['pdcp_after_recovery']=remote(run,'ue',PDCP_EPOCH,
                    {'root':ROOTS['ue'],'case':case,'expected_ms':ms,
                     'offset':row['before']['log_offset'],'log_identity':initial['identity']['log_identity']},25)
                assert row['pdcp_after_recovery']['state_verified']
            row['security_after_recovery']=remote(run,'ue',SECURITY_EPOCH,
                {'root':ROOTS['ue'],'case':case,'offset':row['before']['log_offset'],
                 'log_identity':initial['identity']['log_identity']},25)
            assert row['security_after_recovery']['state_verified'],row['security_after_recovery']
            if '--force-ul-64qam' in original_args:
                row['ul_config_after_recovery']=remote(run,'ue',UL_CONFIG_EPOCH,
                    {'root':ROOTS['ue'],'case':case,'offset':row['before']['log_offset'],
                     'log_identity':initial['identity']['log_identity']},25)
                assert row['ul_config_after_recovery']['received_ul_after_outage']['state_verified']
                if '--tdd-profile' in original_args:
                    profile=original_args[original_args.index('--tdd-profile')+1]
                    row['gnb_tdd_after_recovery']=remote(run,'gnb',GNB_TDD_AFTER_RESTART,
                        {'root':ROOTS['gnb'],'case':current,'profile':profile},25)
                    assert row['gnb_tdd_after_recovery']['verified']
            row['passed'] = True; save()
        proof['passed'] = True
        return current
    except BaseException as error:
        proof['failure'] = {'type': type(error).__name__, 'message': str(error)}
        raise
    finally:
        proof['ended_unix'] = time.time(); save()
        outcome['recovery'] = {'result': str(path/'result.json'), 'passed': proof['passed'],
                               'completed_cycles': sum(r.get('passed') is True for r in proof['cycles'])}
