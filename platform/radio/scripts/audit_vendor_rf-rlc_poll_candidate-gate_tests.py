"""Parser and live /proc tests with a tiny owned synthetic sleeper, never RF."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

HERE=Path(__file__).parent
spec=importlib.util.spec_from_file_location('gate',HERE/'verify_gnb_rlc_poll.py')
g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
checks=[]
for enabled in [False,True]:
    rec={'schema':1,'enabled':enabled,'scope':'process_all_am','selection':'highest_wait_sn' if enabled else 'legacy_wait_head'}
    valid=g.PREFIX+json.dumps(rec)
    assert g.verify_records(valid,enabled)['state_verified'];checks.append('valid-mode-'+str(enabled))
    for text in ['',valid+'\n'+valid,g.PREFIX+'{bad}',valid.replace('process_all_am','drb_only'),
                 valid.replace('"schema": 1','"schema": true'),valid.replace('"schema": 1','"schema": 1, "schema": 1')]:
        assert not g.verify_records(text,enabled)['state_verified']; checks.append('malformed-missing-duplicate-schema')
    assert not g.verify_records(valid,not enabled)['state_verified']; checks.append('mode-mismatch')

C=r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(void) {
 const char *p=getenv("OAI_RLC_POLL_HIGHEST_SN"); int on=p && !strcmp(p,"1");
 fprintf(stderr,"OAI_RLC_POLL_STRATEGY {\"schema\":1,\"enabled\":%s,\"scope\":\"process_all_am\",\"selection\":\"%s\"}\n",on?"true":"false",on?"highest_wait_sn":"legacy_wait_head");
 fflush(stderr); sleep(30); return 0;
}
'''
SUPERVISOR=r'''
import json,os,pathlib,subprocess,sys
import verify_gnb_rlc_poll as g
g.ROOT=pathlib.Path(__file__).resolve().parents[1]
work=g.ROOT/'private'/sys.argv[2]; enabled=sys.argv[3]=='1'; value=sys.argv[4]
exe=g.ROOT/'ran/build-dpdkrf/nr-softmodem';stage=g.ROOT/'candidates/rlc-poll-highest-v2-test'
env=dict(os.environ);env.pop(g.ENV,None)
if value!='absent':env[g.ENV]=value
command=['taskset','-c',str(min(os.sched_getaffinity(0))),str(exe)]
manifest={'role':'gnb','command':command,'files':{str(exe):g.sha(exe)},'env':{g.ENV:'1'} if enabled else {}}
with (work/'radio.log').open('wb') as log:
 child=subprocess.Popen(command,stdout=log,stderr=log,cwd=work,env=env)
 (work/'radio.pid').write_text(str(child.pid));(work/'supervisor.pid').write_text(str(os.getpid()))
 manifest['gnb_rlc_poll']=g.register_launch(g.ROOT,work,manifest,child.pid,enabled,stage)
 (work/'manifest.json').write_text(json.dumps(manifest));child.wait()
'''

def rejected(fn,label):
    try: fn()
    except (ValueError,AssertionError):checks.append(label);return
    raise AssertionError('not rejected: '+label)

with tempfile.TemporaryDirectory(prefix='rlc-gate-fixture-') as td:
    root=Path(td);g.ROOT=root
    build=root/'ran/build-dpdkrf';build.mkdir(parents=True)
    scripts=root/'scripts';scripts.mkdir()
    shutil.copy2(HERE/'verify_gnb_rlc_poll.py',scripts/'verify_gnb_rlc_poll.py')
    (scripts/'radio_session.py').write_text(SUPERVISOR)
    (root/'sleeper.c').write_text(C)
    exe=build/'nr-softmodem'
    subprocess.run(['nice','-n','19','taskset','-c',str(min(os.sched_getaffinity(0))),'gcc','-O0',str(root/'sleeper.c'),'-o',str(exe)],check=True,capture_output=True)
    stage=root/'candidates/rlc-poll-highest-v2-test';stage.mkdir(parents=True)
    state={'phase':'complete','stage':str(stage),'source_sha256':g.SOURCE_SHA,'main_sha256':g.sha(exe),'current':{str(exe):{'sha256':g.sha(exe)}}}
    (stage/'state.json').write_text(json.dumps(state))
    for case,enabled,value in [('on',True,'1'),('off',False,'absent'),('inherited',False,'0')]:
        work=root/'private'/case;work.mkdir(parents=True)
        supervisor=subprocess.Popen([sys.executable,str(scripts/'radio_session.py'),'gnb',case,'1' if enabled else '0',value],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        child=None
        try:
            for _ in range(100):
                if (work/'manifest.json').exists() and g.PREFIX in (work/'radio.log').read_text():break
                time.sleep(.02)
            manifest=json.loads((work/'manifest.json').read_text()); child=int((work/'radio.pid').read_text())
            verify=lambda:g.verify_live(root,work,manifest)
            if case=='inherited':rejected(verify,'inherited-off-env-rejected');continue
            good=verify();assert good['state_verified'] and good['timeout_execution_verified'] is False
            checks.append('real-process-'+case)
            for field,bad in [('start_ticks',manifest['gnb_rlc_poll']['start_ticks']+1),('pid',child+10000),('log_identity',[0,0]),('executable_sha256','0'*64),('case','different')]:
                saved=manifest['gnb_rlc_poll'][field];manifest['gnb_rlc_poll'][field]=bad
                rejected(verify,'binding-'+field+'-rejected');manifest['gnb_rlc_poll'][field]=saved
            manifest['command'].append('unexpected')
            rejected(verify,'live-argv-mismatch-rejected');manifest['command'].pop()
            saved=state['phase'];state['phase']='failed_manual_rollback_required';(stage/'state.json').write_text(json.dumps(state))
            rejected(verify,'failed-stage-rejected');state['phase']=saved;(stage/'state.json').write_text(json.dumps(state))
            old=work/'original.log';(work/'radio.log').rename(old);shutil.copy2(old,work/'radio.log')
            rejected(verify,'replaced-log-rejected')
            info=(work/'radio.log').stat();saved=manifest['gnb_rlc_poll']['log_identity'];manifest['gnb_rlc_poll']['log_identity']=[info.st_dev,info.st_ino]
            rejected(verify,'output-fd-inode-mismatch-rejected')
        finally:
            if child is not None:
                os.kill(child,15) # Only this test's known synthetic sleeper child.
            else:supervisor.terminate()
            out,err=supervisor.communicate(timeout=5)
            assert not err,err.decode()
print(json.dumps({'gate_tests':checks,'count':len(checks),'passed':True,'production_paths_touched':False,'synthetic_sleepers_terminated':True}))
