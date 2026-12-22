"""Bounded UL diagnostic identity gate, sealed to the actual isolated build.

The initialization proof confirms observation is enabled, not that UL succeeded.
The optional shutdown parser does not control radio cleanup or user-plane acceptance.
"""
import argparse, hashlib, json, os, re
from pathlib import Path

ROOT=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
ENV='OAI_UL_OUTCOME_DIAG'
MAIN=ROOT/'ran/build-dpdkrf/nr-softmodem'
EXPECTED_MAIN_SHA256='6190e36c59956c472e56f4e9b9c7b01c0dd3bae3e7e0327cf8a4302f5c4e56d7'
EXPECTED_FILES={
 str(ROOT/'ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c'):'85ebe6657a858334c107e31770c9aff9b29814d1153109e24fd411cc34720ae7',
 str(ROOT/'ran/openair2/LAYER2/NR_MAC_gNB/oai_ul_outcome_diag.h'):'be05797d798c9113fe417e8a98a122ae640db7659965b6ddbd52bd509204a949'}
INIT='OAI_UL_OUTCOME_INIT schema=1 enabled=1 warmup_calls=5000 failure_limit=100 success_phase_limit=40 export=atexit'
MAX_LOG=512*1024*1024

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def start(proc):return int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
def identity(info):return [info.st_dev,info.st_ino]
def checked_files(root):
    assert Path(root)==ROOT and isinstance(EXPECTED_MAIN_SHA256,str) and re.fullmatch('[a-f0-9]{64}',EXPECTED_MAIN_SHA256), 'Unsealed UL outcome build'
    assert len(EXPECTED_FILES)==2, 'Missing sealed UL source/header proof'
    result={str(MAIN):EXPECTED_MAIN_SHA256,**EXPECTED_FILES}
    for path,expected in result.items():
        p=Path(path)
        assert p.resolve()==p and not p.is_symlink() and p.is_file(), 'Unexpected UL diagnostic provenance path'
        assert p.is_relative_to(ROOT) and sha(p)==expected, 'UL diagnostic file hash mismatch'
    return result

def verify_init(raw):
    assert isinstance(raw,bytes)
    found=[]
    for part in raw.split(b'\n'):
        if b'OAI_UL_OUTCOME_INIT' not in part:continue
        line=re.sub(rb'\x1b\[[0-9;]*m',b'',part).decode('ascii').rstrip('\r')
        assert line==INIT, 'Malformed/mismatched UL outcome initialization'
        found.append(part)
    assert raw.endswith(b'\n') or b'OAI_UL_OUTCOME_INIT' not in raw.rsplit(b'\n',1)[-1], 'Incomplete UL initialization'
    assert len(found)==1, 'Exactly one UL outcome initialization is required'
    return {'initialized':True,'scope':'UL observation enabled; no CRC success/throughput claim','warmup_calls':5000}

def launch_binding(root,work,manifest):
    root,work=Path(root),Path(work)
    assert root==ROOT and work.parent==ROOT/'private' and work.resolve()==work and re.fullmatch('[A-Za-z0-9_-]+',work.name)
    assert manifest['role']=='gnb' and manifest['env'].get(ENV)=='1'
    assert manifest['command'][:2]==['taskset','-c'] and manifest['command'][3]==str(MAIN)
    files=checked_files(root)
    assert manifest['files'][str(MAIN)]==EXPECTED_MAIN_SHA256
    return {'schema':1,'case':work.name,'mode':'bounded-ul-outcome-v1','files':files,'helper_sha256':sha(__file__),'log_path':str(work/'radio.log')}

def verify_chest_argument(manifest,actual_argv,prior):
    """Prove the registered receiver's native option, not estimator quality."""
    value=manifest.get('experiment_options',{}).get('gnb_chest_freq')
    if value is None:return None
    assert type(value) is int and value in (0,1)
    assert manifest['role']=='gnb' and manifest['experiment_options'].get('gnb_ul_outcome_diag') is True
    assert prior['state_verified'] is True and prior['executable_sha256']==EXPECTED_MAIN_SHA256
    command=manifest['command']
    assert command[:2]==['taskset','-c'] and command[3]==str(MAIN)
    assert actual_argv==command[3:], 'Actual gNB estimator argv mismatch'
    matches=[i for i,x in enumerate(actual_argv) if x=='--chest-freq' or x.startswith('--chest-freq=')]
    assert len(matches)==1 and actual_argv[matches[0]]=='--chest-freq'
    assert matches[0]+1<len(actual_argv) and actual_argv[matches[0]+1]==str(value)
    return {'state_verified':True,'requested':value,'observed_native_argument':value,
            'implementation':'type1-delay-compensated-interpolation' if value==0 else 'type1-six-pilots-per-PRB-average',
            'proof':'Registered main, strict process binding and actual argv; no invented INIT or RF-quality claim'}


def _gnb_l1_block(text):
    # Mask comments/strings without moving byte positions. This intentionally
    # accepts only the existing single flat L1 instance, not arbitrary config.
    clean=re.sub(r'"(?:\\.|[^"\\])*"|/\*.*?\*/|//[^\n]*|\#[^\n]*',
                 lambda m:''.join('\n' if c=='\n' else ' ' for c in m[0]),text,flags=re.S)
    found=list(re.finditer(r'\bL1s\s*=\s*\(\s*\{',clean))
    assert len(found)==1, 'Exactly one L1s list is required'
    m=found[0];opening=clean.rfind('{',m.start(),m.end());closing=clean.find('}',opening+1)
    assert closing>opening and '{' not in clean[opening+1:closing], 'Nested L1 blocks are not supported'
    assert re.match(r'\s*\)\s*;',clean[closing+1:]), 'Exactly one L1 instance is required'
    assert clean[:m.start()].count('{')==clean[:m.start()].count('}'), 'L1s must be top-level'
    body=clean[opening+1:closing]
    assert re.findall(r'\bnum_cc\s*=\s*([0-9]+)\s*;',body)==['1'], 'Unexpected L1 carrier count'
    return clean,opening,closing


def gnb_ldpc_config_value(text):
    clean,opening,closing=_gnb_l1_block(text)
    all_keys=list(re.finditer(r'\bmax_ldpc_iterations\b',clean))
    assert len(all_keys)==1 and opening<all_keys[0].start()<closing, 'Iteration key missing, duplicated or outside L1s'
    values=re.findall(r'\bmax_ldpc_iterations\s*=\s*([0-9]+)\s*;',clean[opening+1:closing])
    assert len(values)==1 and int(values[0]) in (8,16), 'Unexpected iteration budget'
    return int(values[0])


def configure_gnb_ldpc_iterations(text,value):
    if value is None:return text
    assert type(value) is int and value in (8,16)
    clean,opening,closing=_gnb_l1_block(text)
    assert not re.search(r'\bmax_ldpc_iterations\b',clean), 'Expected the reviewed implicit default; refusing replacement'
    addition='\n  max_ldpc_iterations = '+str(value)+';'
    changed=text[:opening+1]+addition+text[opening+1:]
    assert changed[:opening+1]+changed[opening+1+len(addition):]==text
    assert gnb_ldpc_config_value(changed)==value
    return changed


def bind_gnb_ldpc_iterations(manifest,config,value):
    assert type(value) is int and value in (8,16) and manifest['role']=='gnb'
    config=Path(config)
    assert config.name=='run.conf' and config.parent.parent==ROOT/'private' and re.fullmatch('[A-Za-z0-9_-]+',config.parent.name)
    assert not config.is_symlink() and config.resolve()==config
    command=manifest['command']
    assert command[:2]==['taskset','-c'] and command[3]==str(MAIN)
    assert command.count('-O')==1 and command[command.index('-O')+1]==str(config)
    assert not any('max_ldpc_iterations' in a or 'max-ldpc-iterations' in a or a.startswith('--L1s') for a in command), 'Conflicting native iteration override'
    raw=config.read_bytes();digest=hashlib.sha256(raw).hexdigest()
    assert manifest['files'][str(config)]==digest and manifest['files'][str(MAIN)]==EXPECTED_MAIN_SHA256
    assert gnb_ldpc_config_value(raw.decode('utf-8'))==value
    manifest['experiment_options']['gnb_ldpc_iterations']=value
    binding={'schema':1,'config_path':str(config),'config_sha256':digest,'L1_index':0,'max_ldpc_iterations':value,
             'main_sha256':EXPECTED_MAIN_SHA256,'proof':'Registered main and exact single-L1 configuration; real CRC/HARQ unchanged'}
    manifest['gnb_ldpc_iteration_diagnostic']=binding
    return binding


def verify_ldpc_config(root,work,manifest,actual_argv,prior):
    value=manifest.get('experiment_options',{}).get('gnb_ldpc_iterations')
    if value is None:return None
    assert Path(root)==ROOT and manifest['experiment_options'].get('gnb_ul_outcome_diag') is True
    assert prior['state_verified'] is True and prior['executable_sha256']==EXPECTED_MAIN_SHA256
    assert actual_argv==manifest['command'][3:], 'Actual config-loading argv mismatch'
    expected=manifest['gnb_ldpc_iteration_diagnostic']
    # bind uses only the current file/command/main hash, not the saved binding.
    shadow={**manifest,'experiment_options':dict(manifest['experiment_options'])}
    observed=bind_gnb_ldpc_iterations(shadow,Path(work)/'run.conf',value)
    assert observed==expected, 'Iteration configuration changed since launch'
    return {'state_verified':True,'requested':value,'observed_config':observed,
            'proof':'Known parser and registered main, actual -O argv and SHA-bound run.conf; no invented decoder INIT or performance claim'}


UL_BLER_SOURCE_FILES={
 str(ROOT/'ran/openair2/GNB_APP/gnb_config.c'):'8532a4eb8c978be6bb7ed814225d46342ad1db70b785523c3ef337b8f94f5f71',
 str(ROOT/'ran/openair2/GNB_APP/MACRLC_nr_paramdef.h'):'2480d1c4aac0019c9ccb6241155012a9e1b6eefeeb4420a4b106b2c9bbe76754',
 str(ROOT/'ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch_default_policies.c'):'c95961a0819d006c06d51c907aedad9039d411c874b65017dfe66a3bad995307'}

def _ul_mac_block(text):
    clean=re.sub(r'"(?:\\.|[^"\\])*"|/\*.*?\*/|//[^\n]*|\#[^\n]*',
                 lambda m:''.join('\n' if c=='\n' else ' ' for c in m[0]),text,flags=re.S)
    found=list(re.finditer(r'\bMACRLCs\s*=\s*\(\s*\{',clean))
    assert len(found)==1,'Exactly one MACRLCs list is required'
    match=found[0];opening=clean.rfind('{',match.start(),match.end());closing=clean.find('}',opening+1)
    assert closing>opening and '{' not in clean[opening+1:closing],'Nested MAC blocks unsupported'
    assert re.match(r'\s*\)\s*;',clean[closing+1:]),'Exactly one MAC instance is required'
    assert clean[:match.start()].count('{')==clean[:match.start()].count('}'),'MACRLCs must be top-level'
    assert re.findall(r'\bnum_cc\s*=\s*([0-9]+)\s*;',clean[opening+1:closing])==['1'],'Unexpected MAC carrier count'
    assert not re.search(r'\bdisable_harq\b',clean),'Refusing independent HARQ disabling config'
    return clean,opening,closing

def _ul_key(clean,opening,closing,key,required=True):
    matches=list(re.finditer(r'\b'+re.escape(key)+r'\b',clean))
    if not matches and not required:return None
    assert len(matches)==1 and opening<matches[0].start()<closing,'Missing, duplicate or misplaced '+key
    values=re.findall(r'\b'+re.escape(key)+r'\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*;',clean[opening+1:closing])
    assert len(values)==1,'Malformed '+key
    return values[0]

def ul_bler_config_values(text):
    clean,opening,closing=_ul_mac_block(text)
    keys=('ul_bler_target_lower','ul_bler_target_upper','ul_min_mcs','ul_max_mcs','ul_harq_round_max')
    raw={key:_ul_key(clean,opening,closing,key) for key in keys}
    assert raw['ul_bler_target_lower'] in ('0.05','0.11') and raw['ul_bler_target_upper']=='0.15','Unexpected UL BLER thresholds'
    assert raw['ul_min_mcs']=='0' and raw['ul_max_mcs']=='28' and raw['ul_harq_round_max']=='4','Unexpected UL MCS/HARQ limits'
    return {k:(float(v) if 'bler' in k else int(v)) for k,v in raw.items()}

def configure_ul_bler_target_lower(text,value):
    if value is None:return text
    assert type(value) is float and value in (0.05,0.11),'Unsupported UL BLER lower threshold'
    clean,opening,closing=_ul_mac_block(text)
    assert _ul_key(clean,opening,closing,'ul_max_mcs')=='28','Expected existing UL max28'
    for key in ('ul_bler_target_lower','ul_bler_target_upper','ul_min_mcs','ul_harq_round_max'):
        assert _ul_key(clean,opening,closing,key,False) is None,'Expected reviewed implicit default for '+key
    addition='\n  ul_bler_target_lower = '+format(value,'.2f')+';\n  ul_bler_target_upper = 0.15;\n  ul_min_mcs = 0;\n  ul_harq_round_max = 4;'
    changed=text[:opening+1]+addition+text[opening+1:]
    assert changed[:opening+1]+changed[opening+1+len(addition):]==text,'Unexpected config changes'
    assert ul_bler_config_values(changed)['ul_bler_target_lower']==value
    return changed

def bind_ul_bler_target_lower(manifest,config,value):
    assert type(value) is float and value in (0.05,0.11) and manifest['role']=='gnb'
    assert manifest['experiment_options'].get('gnb_ul_outcome_diag') is True,'UL BLER comparison needs registered diagnostic'
    config=Path(config);work=config.parent
    assert config.name=='run.conf' and work.parent==ROOT/'private' and re.fullmatch('[A-Za-z0-9_-]+',work.name)
    assert not config.is_symlink() and config.resolve()==config
    command=manifest['command']
    assert command[:2]==['taskset','-c'] and command[3]==str(MAIN)
    assert command.count('-O')==1 and command[command.index('-O')+1]==str(config),'Wrong effective config path'
    forbidden=('ul_bler','ul-bler','ul_min_mcs','ul_max_mcs','ul_harq_round_max','disable-harq','disable_harq','--MACRLCs','--phy-test')
    assert not any(any(k in a for k in forbidden) for a in command),'Conflicting native UL override'
    raw=config.read_bytes();digest=hashlib.sha256(raw).hexdigest()
    assert manifest['files'][str(config)]==digest and manifest['files'][str(MAIN)]==EXPECTED_MAIN_SHA256
    values=ul_bler_config_values(raw.decode());assert values['ul_bler_target_lower']==value
    for name,expected in UL_BLER_SOURCE_FILES.items():
        p=Path(name);assert p.resolve()==p and not p.is_symlink() and sha(p)==expected,'Native configuration loader changed'
    binding={'schema':1,'case':work.name,'config_path':str(config),'config_sha256':digest,'MACRLC_index':0,
             'effective_config':values,'main_sha256':EXPECTED_MAIN_SHA256,'native_parser_files':dict(UL_BLER_SOURCE_FILES),
             'mcs_limit_scope':'Configured maximum28; the native modulation-table maximum can be lower (current table1 caps at27)',
             'proof':'Registered native main, exact single-MAC config and standard TYPE_DOUBLE loader; real CRC and HARQ unchanged'}
    manifest['experiment_options']['ul_bler_target_lower']=value
    manifest['ul_bler_target_diagnostic']=binding
    return binding

def verify_ul_bler_config(root,work,manifest,actual_argv,prior):
    value=manifest.get('experiment_options',{}).get('ul_bler_target_lower')
    if value is None:return None
    assert Path(root)==ROOT and prior['state_verified'] is True and prior['executable_sha256']==EXPECTED_MAIN_SHA256
    assert actual_argv==manifest['command'][3:],'Actual UL config-loading argv mismatch'
    expected=manifest['ul_bler_target_diagnostic']
    shadow={**manifest,'experiment_options':dict(manifest['experiment_options'])}
    observed=bind_ul_bler_target_lower(shadow,Path(work)/'run.conf',value)
    assert observed==expected,'UL BLER configuration changed after launch'
    return {'state_verified':True,'requested':value,'observed_config':observed,
            'proof':'Strict process/argv identity plus native parser provenance and SHA-bound run.conf; no invented BLER measurement'}


def verify_live(root,work,manifest):
    from verify_gnb_rlc_poll import verify_live as verify_registered_rlc
    root,work=Path(root),Path(work)
    assert manifest['experiment_options'].get('gnb_ul_outcome_diag') is True
    assert manifest['gnb_ul_outcome_diag']==launch_binding(root,work,manifest)
    # Reuse the existing strict registered-main/case/supervisor/argv/start/logFD gate.
    prior=verify_registered_rlc(root,work,manifest)
    assert prior['state_verified'] is True and prior['executable_sha256']==EXPECTED_MAIN_SHA256
    pid=prior['pid'];proc=Path('/proc')/str(pid)
    assert start(proc)==prior['start_ticks']
    argv=[x.decode() for x in (proc/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')]
    chest=verify_chest_argument(manifest,argv,prior)
    iterations=verify_ldpc_config(root,work,manifest,argv,prior)
    bler=verify_ul_bler_config(root,work,manifest,argv,prior)
    actual=[x.split(b'=',1)[1] for x in (proc/'environ').read_bytes().split(b'\0') if x.startswith((ENV+'=').encode())]
    assert actual==[b'1'] and manifest['env'][ENV]=='1', 'Actual UL diagnostic environment mismatch'
    log=work/'radio.log';assert not log.is_symlink()
    with log.open('rb') as stream:
        info=os.fstat(stream.fileno());assert identity(info)==prior['log_identity'] and info.st_size<=MAX_LOG
        for fd in ('1','2'):assert identity((proc/'fd'/fd).stat())==identity(info)
        raw=stream.read(info.st_size)
    observed=verify_init(raw)
    table=None
    if manifest.get('experiment_options',{}).get('force_ul_64qam'):
        from ul_mcs_table_guard import bind,gnb_tables,post_pdu_gnb_row
        assert manifest['ul_mcs_table']==bind(root,work,manifest)
        assert argv==manifest['command'][3:]
        raw,fresh=post_pdu_gnb_row(log,raw,identity(info),manifest['ul_mcs_table']['expected_table_index'])
        table={'state_verified':True,'binding':manifest['ul_mcs_table'],'observed':gnb_tables(raw,manifest['ul_mcs_table']['expected_table_index']),'post_pdu':fresh}
    assert start(proc)==prior['start_ticks'] and int((work/'radio.pid').read_text())==pid
    assert (proc/'exe').resolve()==MAIN and (proc/'cwd').resolve()==work and sha(proc/'exe')==EXPECTED_MAIN_SHA256
    result={'state_verified':True,'configuration_verified':True,'case':work.name,'pid':pid,'start_ticks':prior['start_ticks'],
            'executable_sha256':EXPECTED_MAIN_SHA256,'actual_environment':{ENV:'1'},'observed':observed,
            'binding':manifest['gnb_ul_outcome_diag'],'log_identity':identity(info),'prefix_bytes':len(raw),
            'prefix_sha256':hashlib.sha256(raw).hexdigest(),'shutdown_snapshot_required_for_bucket_analysis':True,
            'cleanup_gate':False}
    if chest is not None:result['channel_estimator_verification']=chest
    if iterations is not None:result['ldpc_iteration_verification']=iterations
    if bler is not None:result['ul_bler_target_verification']=bler
    if table is not None:result['ul_mcs_table_verification']=table
    return result

def parse_shutdown(raw):
    verify_init(raw)
    final_re=re.compile(rb'OAI_UL_OUTCOME_FINAL schema=1 calls=(\d+) invalid=(\d+) warmup_calls=5000 failures_saved=(\d+) successes_saved=(\d+) scope=shutdown_snapshot')
    bucket_re=re.compile(rb'OAI_UL_OUTCOME_BUCKET window=(all|after5000) parity=([01]) slot=(\d+) round=([0-3]) ok=(\d+) fail=(\d+) dtx=(\d+)')
    finals=[];buckets=[];seen=set()
    for part in raw.split(b'\n'):
        line=re.sub(rb'\x1b\[[0-9;]*m',b'',part).rstrip(b'\r')
        if b'OAI_UL_OUTCOME_FINAL' in line:
            m=final_re.fullmatch(line);assert m,'Malformed final diagnostic record';finals.append([int(x) for x in m.groups()])
        if b'OAI_UL_OUTCOME_BUCKET' in line:
            m=bucket_re.fullmatch(line);assert m,'Malformed diagnostic bucket'
            w=m[1].decode();p,s,r,ok,fail,dtx=[int(m[i]) for i in range(2,8)]
            assert s<20 and (w,p,s,r) not in seen;seen.add((w,p,s,r))
            buckets.append({'window':w,'parity':p,'slot':s,'round':r,'ok':ok,'fail':fail,'dtx':dtx})
    assert len(finals)==1 and raw.endswith(b'\n'), 'Missing/partial/duplicate shutdown summary'
    calls,invalid,nf,ns=finals[0];assert invalid<=calls and nf<=100 and ns<=40
    totals={w:{k:sum(x[k] for x in buckets if x['window']==w) for k in ('ok','fail','dtx')} for w in ('all','after5000')}
    coherent=totals['all']['ok']+totals['all']['fail']==calls-invalid
    return {'snapshot_present':True,'calls':calls,'invalid':invalid,'failures_saved':nf,'successes_saved':ns,'buckets':buckets,'totals':totals,
            'aggregate_snapshot_coherent':coherent,'scope':'Atomic fields sampled at shutdown; not guaranteed simultaneous. No payload is parsed.',
            'cleanup_gate':False,'performance_acceptance_gate':False}

def verify_shutdown(root,work,manifest,live):
    root,work=Path(root),Path(work)
    assert live['state_verified'] is True and live['case']==work.name
    assert manifest['gnb_ul_outcome_diag']==live['binding']==launch_binding(root,work,manifest)
    proc=Path('/proc')/str(live['pid'])
    assert not proc.exists() or start(proc)!=live['start_ticks'], 'Radio is still running; shutdown diagnostic unavailable'
    log=work/'radio.log';assert not log.is_symlink()
    with log.open('rb') as f:
        info=os.fstat(f.fileno());assert identity(info)==live['log_identity'] and info.st_size<=MAX_LOG
        raw=f.read()
    n=live['prefix_bytes'];assert len(raw)>=n and hashlib.sha256(raw[:n]).hexdigest()==live['prefix_sha256']
    result=parse_shutdown(raw);result.update(case=work.name,log_sha256=hashlib.sha256(raw).hexdigest(),live_identity_verified=True)
    if manifest.get('experiment_options',{}).get('force_ul_64qam'):
        from ul_mcs_table_guard import bind,gnb_tables
        expected=bind(root,work,manifest)
        assert live['ul_mcs_table_verification']['state_verified'] is True and live['ul_mcs_table_verification']['binding']==manifest['ul_mcs_table']==expected
        result['ul_mcs_table_verification']={'verified':True,'binding':expected,'observed':gnb_tables(raw,manifest['ul_mcs_table']['expected_table_index'])}
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('case');p.add_argument('--final-only',action='store_true');a=p.parse_args()
    assert re.fullmatch('[A-Za-z0-9_-]+',a.case)
    work=ROOT/'private'/a.case;manifest=json.loads((work/'manifest.json').read_text())
    if a.final_only:
        live=json.loads((work/'ul-outcome-verification.json').read_text());result=verify_shutdown(ROOT,work,manifest,live);name='ul-outcome-final.json'
    else:result=verify_live(ROOT,work,manifest);name='ul-outcome-verification.json'
    (work/name).write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)

if __name__=='__main__':main()
