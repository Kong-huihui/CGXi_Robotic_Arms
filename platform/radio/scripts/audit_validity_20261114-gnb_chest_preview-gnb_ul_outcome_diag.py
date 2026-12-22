"""Bounded UL diagnostic identity gate, sealed to the actual isolated build.

The initialization proof confirms observation is enabled, not that UL succeeded.
The optional shutdown parser does not control radio cleanup or user-plane acceptance.
"""
import argparse, hashlib, json, os, re
from pathlib import Path

ROOT=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
ENV='OAI_UL_OUTCOME_DIAG'
MAIN=ROOT/'ran/build-dpdkrf/nr-softmodem'
EXPECTED_MAIN_SHA256='c797f8bf48e1a108627fc765f1d39b7e58df73d1cac9074d77a1a521598efb43'
EXPECTED_FILES={
 str(ROOT/'ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c'):'739241b22083cdb4bd2e03d2d5dbc5b2a44b5edaf7504570042cff4eea7ab44a',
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
    actual=[x.split(b'=',1)[1] for x in (proc/'environ').read_bytes().split(b'\0') if x.startswith((ENV+'=').encode())]
    assert actual==[b'1'] and manifest['env'][ENV]=='1', 'Actual UL diagnostic environment mismatch'
    log=work/'radio.log';assert not log.is_symlink()
    with log.open('rb') as stream:
        info=os.fstat(stream.fileno());assert identity(info)==prior['log_identity'] and info.st_size<=MAX_LOG
        for fd in ('1','2'):assert identity((proc/'fd'/fd).stat())==identity(info)
        raw=stream.read(info.st_size)
    observed=verify_init(raw)
    assert start(proc)==prior['start_ticks'] and int((work/'radio.pid').read_text())==pid
    assert (proc/'exe').resolve()==MAIN and (proc/'cwd').resolve()==work and sha(proc/'exe')==EXPECTED_MAIN_SHA256
    result={'state_verified':True,'configuration_verified':True,'case':work.name,'pid':pid,'start_ticks':prior['start_ticks'],
            'executable_sha256':EXPECTED_MAIN_SHA256,'actual_environment':{ENV:'1'},'observed':observed,
            'binding':manifest['gnb_ul_outcome_diag'],'log_identity':identity(info),'prefix_bytes':len(raw),
            'prefix_sha256':hashlib.sha256(raw).hexdigest(),'shutdown_snapshot_required_for_bucket_analysis':True,
            'cleanup_gate':False}
    if chest is not None:result['channel_estimator_verification']=chest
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
