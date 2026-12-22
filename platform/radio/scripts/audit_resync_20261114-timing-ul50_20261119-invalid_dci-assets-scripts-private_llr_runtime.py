"""Default-OFF private LLR gate template; seal against a built main before use.

This helper never starts/stops RF. It composes the existing PRACH/FO live gates,
then verifies capture-specific actual environment, mapped decoder and collector.
Raw LLR remains in a fresh private case directory and is not a Git artifact.
"""
from pathlib import Path
import argparse, hashlib, json, os, re

ROOT=Path('/home/kong/fix_oran/hardware_migration_20261113')
MAIN_SHA='4c91fc157a2cdbb3932c728b6bbd3f9dc60135d77d298491a82549f24971e20b'
PRACH_HELPER_SHA='8f41d0f18a301b11af9fe0afb01f10f9a4ac66f11dece8cf503e974f52f0c2d0'
FO_HELPER_SHA='c1b06c28d28538c9746cbe1960c572e721d2062503dc9546bebe031a0e02fe41'
SOURCE_SHA='4da3d0604e82c53ea1e14552642f9fd810f1e66b69d69f37935eb8388bab4e50'
HEADER_SHA='3f38666947b2e8bec277423ebc5c644cf94efdbbc823dc1c108d28b13c763ab3'
LDPC_SHA='1d44cd37714273e53a18428654c776df945536c8ccf40e6f91f1656223a53af5'
LOWER_SHA='60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60'
KEYS=('OAI_PRIVATE_LLR_CAPTURE','OAI_PRIVATE_LLR_DIR')
MODE='private-post-crc-rv0-llr-v1'
READY='PRIVATE_LLR_STATUS ready=1 max_records=12 collector_cpu=12 policy=OTHER copy_after_final_crc=1'

def require(ok,why):
    if not ok:raise ValueError(why)

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def manifest_contract_sha(manifest):
    # radio_session appends mapped-library/HARQ proof after startup. Bind the
    # immutable launch contract instead of mistaking those append-only proofs
    # for a changed radio identity.
    keys=('role','command','env','experiment_options','files','rf_channel_plan',
          'private_llr_capture','ue_prach_linear_amp','ue_fo_phase_continuous','ue_software_fo','ue_sync_iq_gain')
    payload={key:manifest.get(key) for key in keys}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def expected_files(root=ROOT):
    return {str(root/'ran/build-dpdkrf/nr-uesoftmodem'):MAIN_SHA,
      str(root/'ran/openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c'):SOURCE_SHA,
      str(root/'ran/common/utils/nr/nr_private_llr_capture.h'):HEADER_SHA,
      str(root/'ran/build-dpdkrf/libldpc.so'):LDPC_SHA,
      str(root/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so'):LOWER_SHA}

def validate_cli(a,platform=False):
    import ue_prach_linear_amp as prach
    require(getattr(a,'ue_private_llr_capture',False) is True,'Explicit capture required')
    prach.validate_cli(a,platform)
    require(getattr(a,'ue_ldpc_input_shift',None)==0,'Capture requires explicit LDPC inputshift0')
    require(not getattr(a,'reference_reliable_v2',False),'Reference binary has no registered capture')
    require(not getattr(a,'harq_link_diag',False),'Disable HARQ trace for unique unnamed LLR collector identity')

def scrub(env):
    for key in KEYS:env.pop(key,None)

def registry(root):
    require(root==ROOT and root.resolve()==root,'Unexpected UE root')
    for value in (MAIN_SHA,PRACH_HELPER_SHA,FO_HELPER_SHA):require(re.fullmatch('[0-9a-f]{64}',value),'Unsealed runtime helper')
    path=root/'configs/private-llr-registry.json'
    require(path.is_file() and not path.is_symlink() and path.resolve()==path,'Invalid capture registry')
    raw=path.read_bytes();item=json.loads(raw)
    require(item=={'schema':1,'mode':MODE,'files':expected_files(root)},'Capture registry differs from exact sealed files')
    for name,digest in item['files'].items():
        p=Path(name);require(p.is_file() and not p.is_symlink() and p.resolve()==p and sha(p)==digest,'Registered capture file changed '+name)
    import ue_prach_linear_amp as prach
    import ue_fo_phase_continuous as fo
    require(sha(prach.__file__)==PRACH_HELPER_SHA and sha(fo.__file__)==FO_HELPER_SHA,'Dependency gate changed')
    require(prach.EXPECTED_FILES['ran/build-dpdkrf/nr-uesoftmodem']==MAIN_SHA and fo.EXPECTED_FILES['ran/build-dpdkrf/nr-uesoftmodem']==MAIN_SHA,'Dependency gate registers another main')
    return item,hashlib.sha256(raw).hexdigest()

def case_directory(root,work):
    require(work.parent==root/'private' and work.resolve()==work and re.fullmatch('[A-Za-z0-9_-]+',work.name),'Invalid private case')
    return work/'llr-capture'

def activate(root,work,a,env):
    validate_cli(a);registry(root);directory=case_directory(root,work)
    require(not directory.exists() and not directory.is_symlink(),'Capture case directory already exists')
    directory.mkdir(mode=0o700)
    require(directory.stat().st_uid==os.geteuid() and directory.stat().st_mode&0o777==0o700,'Capture directory ownership/mode')
    # The explicit no-HARQ capture profile also clears inherited trace settings.
    # Otherwise constructor-created HARQ collectors could masquerade as this
    # unnamed bounded collector despite a disabled CLI flag.
    env.pop('OAI_HARQ_LINK_DIAG',None);env.pop('OAI_HARQ_LINK_STRIDE',None)
    env.update(OAI_PRIVATE_LLR_CAPTURE='1',OAI_PRIVATE_LLR_DIR=str(directory),DPDKRF_LDPC_INPUT_SHIFT='0')
    return {'directory':str(directory),'mode':MODE,'case':work.name}

def launch_binding(root,work,manifest,binding):
    item,digest=registry(root);directory=case_directory(root,work)
    require(manifest['role']=='ue' and manifest['experiment_options'].get('ue_private_llr_capture') is True,'Capture manifest option absent')
    require(binding=={'directory':str(directory),'mode':MODE,'case':work.name},'Capture activation binding changed')
    expected={'OAI_PRIVATE_LLR_CAPTURE':'1','OAI_PRIVATE_LLR_DIR':str(directory),'DPDKRF_LDPC_INPUT_SHIFT':'0'}
    require(all(manifest['env'].get(k)==v for k,v in expected.items()),'Capture manifest environment mismatch')
    require(manifest['files'][str(root/'ran/build-dpdkrf/nr-uesoftmodem')]==MAIN_SHA,'Capture manifest main mismatch')
    return {**binding,'registry_sha256':digest,'helper_sha256':sha(__file__),'main_sha256':MAIN_SHA,'environment':expected}

def verify_log(text):
    clean=re.sub(r'\x1b\[[0-9;]*m','',text);count=0;errors=[]
    for line in clean.splitlines(keepends=True):
        at=line.find('PRIVATE_LLR_STATUS')
        if at<0:continue
        if not line.endswith('\n') or line[at:].strip()!=READY:errors.append('Malformed/failed/incomplete capture initialization')
        else:count+=1
    if count!=1:errors.append('Exactly one capture ready record required')
    return {'state_verified':not errors,'errors':errors,'initializations':count}

def collector_candidates(pid):
    rows=[]
    for task in (Path('/proc')/str(pid)/'task').iterdir():
        tid=int(task.name)
        try:
            policy=os.sched_getscheduler(tid);nice=os.getpriority(os.PRIO_PROCESS,tid);cpus=sorted(os.sched_getaffinity(tid))
            if policy==os.SCHED_OTHER and nice==19 and cpus==[12]:
                stat=(task/'stat').read_text().rsplit(')',1)[1].split()
                rows.append({'tid':tid,'start_ticks':int(stat[19]),'comm':(task/'comm').read_text().strip(),'policy':policy,'nice':nice,'cpus':cpus})
        except (FileNotFoundError,ProcessLookupError):pass
    return rows

def collector(pid):
    rows=collector_candidates(pid)
    require(len(rows)==1,'Capture collector identity ambiguous or missing')
    return rows[0]

def matches_registered_main(manifest):
    return bool(re.fullmatch('[0-9a-f]{64}',MAIN_SHA) and manifest.get('files',{}).get(str(ROOT/'ran/build-dpdkrf/nr-uesoftmodem'))==MAIN_SHA)

def check_off_evidence(manifest_env,actual_env,text,has_binding,candidates):
    require(not any(k in manifest_env or k.encode() in actual_env for k in KEYS),'Capture environment present in OFF case')
    require('PRIVATE_LLR_STATUS' not in text and not has_binding,'Capture initialization/binding present in OFF case')
    no_harq=b'OAI_HARQ_LINK_DIAG' not in actual_env and 'OAI_HARQ_LINK_DIAG' not in manifest_env
    if no_harq:require(candidates==[],'Unexpected CPU12 CFS nice19 collector in matched OFF case')
    return {'actual_capture_env_absent':True,'capture_ready_log_absent':True,'collector_absence_checked':no_harq,
      'matched_no_HARQ_OFF_baseline':no_harq,'collector_candidates':candidates if no_harq else None}

def verify_off(root,work,manifest,text):
    registry(root)
    require(matches_registered_main(manifest) and not manifest['experiment_options'].get('ue_private_llr_capture'),'Not an OFF combined-main case')
    if manifest['experiment_options'].get('ue_fo_phase_continuous'):
        import ue_fo_phase_continuous as base
    else:
        import ue_prach_linear_amp as base
    actual=base.verify_live(root,work,manifest,text)
    require(actual['state_verified'],'Required radio identity/execution gate failed')
    pid=actual['identity']['pid'];proc=Path('/proc')/str(pid)
    env=dict(x.split(b'=',1) for x in (proc/'environ').read_bytes().split(b'\0') if b'=' in x)
    no_harq=b'OAI_HARQ_LINK_DIAG' not in env and 'OAI_HARQ_LINK_DIAG' not in manifest['env']
    # Unnamed HARQ collectors legitimately share this policy. Only the matched
    # no-HARQ OFF baseline supports an unambiguous zero-collector assertion.
    rows=collector_candidates(pid) if no_harq else None
    proof=check_off_evidence(manifest['env'],env,text,'private_llr_capture' in manifest,rows)
    require(int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])==actual['identity']['start_ticks'],'OFF process generation changed')
    return {'state_verified':True,'identity':actual['identity'],**proof,
      'limit':'Collector absence is asserted only without HARQ trace; no binary/time equivalence is claimed.'}

def verify_live(root,work,manifest,text):
    item,digest=registry(root);binding=manifest['private_llr_capture'];directory=case_directory(root,work)
    require(binding['mode']==MODE and binding['case']==work.name and binding['directory']==str(directory),'Stale capture case')
    require(binding['registry_sha256']==digest and binding['helper_sha256']==sha(__file__) and binding['main_sha256']==MAIN_SHA,'Stale capture gate')
    require(manifest['experiment_options'].get('ue_private_llr_capture') is True and manifest['experiment_options'].get('ue_ldpc_input_shift')==0,'Capture options mismatch')
    require('OAI_HARQ_LINK_DIAG' not in manifest['env'],'Concurrent HARQ collectors make LLR identity ambiguous')
    if manifest['experiment_options'].get('ue_fo_phase_continuous'):
        import ue_fo_phase_continuous as base
    else:
        import ue_prach_linear_amp as base
    actual=base.verify_live(root,work,manifest,text)
    require(actual['state_verified'],'Parent radio identity/execution gate failed')
    pid=actual['identity']['pid'];proc=Path('/proc')/str(pid)
    current_start=int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
    require(binding['pid']==pid and binding['start_ticks']==current_start,'Capture process generation mismatch')
    require(binding['log_identity']==[ (work/'radio.log').stat().st_dev,(work/'radio.log').stat().st_ino ],'Capture log changed')
    supervisor=int((work/'supervisor.pid').read_text())
    require(int((proc/'stat').read_text().rsplit(')',1)[1].split()[1])==supervisor,'Capture supervisor parent mismatch')
    supervisor_proc=Path('/proc')/str(supervisor)
    supervisor_args=(supervisor_proc/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')
    require(str(root/'scripts/radio_session.py').encode() in supervisor_args and work.name.encode() in supervisor_args,'Unexpected capture supervisor argv')
    env=dict(x.split(b'=',1) for x in (proc/'environ').read_bytes().split(b'\0') if b'=' in x)
    require(b'OAI_HARQ_LINK_DIAG' not in env,'Actual HARQ collector must be disabled for this capture')
    expected={'OAI_PRIVATE_LLR_CAPTURE':'1','OAI_PRIVATE_LLR_DIR':str(directory),'DPDKRF_LDPC_INPUT_SHIFT':'0'}
    require(binding['environment']==expected and all(env.get(k.encode())==v.encode() and manifest['env'].get(k)==v for k,v in expected.items()),'Actual capture environment differs')
    maps=(proc/'maps').read_text();mapped={row.split(None,5)[5] for row in maps.splitlines() if len(row.split(None,5))==6}
    for path in (root/'ran/build-dpdkrf/libldpc.so',root/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so'):
        require(str(path) in mapped and sha(path)==item['files'][str(path)],'Actual decoder/lower mapping differs')
    require(not any('libldpc' in p and p!=str(root/'ran/build-dpdkrf/libldpc.so') or 'libdpdkrf.so' in p and p!=str(root/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so') for p in mapped),'Deleted or alternative decoder/lower mapping')
    result=verify_log(text);require(result['state_verified'],'Capture initialization failed')
    result.update(identity=actual['identity'],collector=collector(pid),case=work.name,mode=MODE,directory=str(directory),
      synthetic=False,identity_gate_passed=True,radio_stopped=False,exe_sha256=MAIN_SHA,decoder_library_sha256=LDPC_SHA,
      source_sha256=SOURCE_SHA,registry_sha256=digest,helper_sha256=sha(__file__),
      manifest_sha256_at_gate=sha(work/'manifest.json'),manifest_contract_sha256=manifest_contract_sha(manifest),fo_phase_continuous=bool(manifest['experiment_options'].get('ue_fo_phase_continuous')),
      capture_limits={'records':12,'buffers':4,'RV':0,'first_rx':1,'MCS':[19,20,21],'input_shift':0},
      timing_limit='Post-CRC copy can delay ACK. Diagnostic run is not a clean throughput acceptance baseline.')
    require(int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])==current_start,'Process changed during capture gate')
    return result

def save_live_proof(work,result):
    require(result['state_verified'] is True and result['identity_gate_passed'] is True,'Cannot save failed gate')
    target=work/'private-llr-live-proof.json'
    raw=(json.dumps(result,indent=2)+'\n').encode()
    # Repeated control checks must agree with the first proof, not overwrite it.
    if target.exists():
        old=json.loads(target.read_text())
        for key in ('identity','collector','case','directory','exe_sha256','source_sha256','registry_sha256','manifest_contract_sha256'):
            require(old[key]==result[key],'Live capture binding changed '+key)
        return str(target)
    fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw)
    return str(target)

def stopped_provenance(root,work):
    registry(root);path=work/'private-llr-live-proof.json'
    require(path.is_file() and not path.is_symlink(),'Missing capture live proof')
    proof=json.loads(path.read_text());manifest=json.loads((work/'manifest.json').read_text())
    require(proof['state_verified'] is True and proof['identity_gate_passed'] is True and proof['radio_stopped'] is False,'Invalid live proof')
    require(proof['case']==work.name and proof['directory']==str(case_directory(root,work)) and proof['manifest_contract_sha256']==manifest_contract_sha(manifest),'Postflight case/manifest changed')
    binding=manifest['private_llr_capture'];pid=binding['pid'];proc=Path('/proc')/str(pid)
    try:start=int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
    except (FileNotFoundError,ProcessLookupError):start=None
    require(start!=binding['start_ticks'],'Captured radio generation is still running')
    require(proof['identity']['pid']==pid and proof['identity']['start_ticks']==binding['start_ticks'] and proof['exe_sha256']==MAIN_SHA and proof['decoder_library_sha256']==LDPC_SHA and proof['source_sha256']==SOURCE_SHA,'Postflight identity mismatch')
    directory=case_directory(root,work);require(directory.is_dir() and not directory.is_symlink(),'Capture directory changed')
    summary=json.loads((directory/'summary.json').read_text())
    require(summary.get('pending')==0 and summary.get('io_errors')==0 and summary.get('reserved')==summary.get('written'),'Collector incomplete; keep private files for separate review')
    require(1<=summary.get('written',-1)<=12,'No eligible records or quota violation')
    provenance={**proof,'radio_stopped':True,'live_proof_sha256':sha(path),'collector_summary_sha256':sha(directory/'summary.json')}
    fd=os.open(directory/'provenance.json',os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as f:json.dump(provenance,f,indent=2);f.write('\n')
    return {'directory':str(directory),'provenance':str(directory/'provenance.json'),'records':summary['written'],'radio_generation_stopped':True}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--case',required=True)
    mode=p.add_mutually_exclusive_group();mode.add_argument('--postflight',action='store_true');mode.add_argument('--off',action='store_true');a=p.parse_args()
    require(re.fullmatch('[A-Za-z0-9_-]+',a.case),'Invalid case name');work=ROOT/'private'/a.case
    if a.postflight:print(json.dumps(stopped_provenance(ROOT,work)))
    elif a.off:
        manifest=json.loads((work/'manifest.json').read_text());print(json.dumps(verify_off(ROOT,work,manifest,(work/'radio.log').read_text(errors='replace'))))
    else:
        manifest=json.loads((work/'manifest.json').read_text());result=verify_live(ROOT,work,manifest,(work/'radio.log').read_text(errors='replace'))
        result['live_proof']=save_live_proof(work,result);print(json.dumps(result))
