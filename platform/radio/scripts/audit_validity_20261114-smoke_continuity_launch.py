"""Authorized gNB-only non-RF root0700 scratch smoke. Never edits production."""
from pathlib import Path
import hashlib, json, shlex, sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from continuity_launch import LAUNCH
from remote_ops import connect

def main():
    # Only substitute the fixed deployment root with a new private scratch root.
    # The actual checks/open/Popen/argv/kwargs remain byte-for-byte LAUNCH code.
    expression="root=Path('/home/'+('yuzhuo' if v['role']=='gnb' else 'kong')+'/fix_oran/hardware_migration_20261113')"
    assert LAUNCH.count(expression)==1
    launch=LAUNCH.replace(expression,'root=Path(scratch_root)')
    dummy="import os,json,time\nfrom pathlib import Path\ntime.sleep(0.2)\nresult={'dummy_only':True,'uid':os.geteuid(),'cwd':os.getcwd(),'argv':__import__('sys').argv}\nprint(json.dumps(result),flush=True)\nPath('smoke-result.json').write_text(json.dumps(result))\n"
    remote='''from pathlib import Path
import contextlib,hashlib,io,json,os,shlex,stat,subprocess,sys,tempfile,time
assert os.geteuid()==0
scratch_root=tempfile.mkdtemp(prefix='oran-continuity-launch-smoke-')
root=Path(scratch_root);os.chmod(root,0o700)
(root/'scripts').mkdir(mode=0o700);(root/'private').mkdir(mode=0o700)
work=root/'private/smoke';work.mkdir(mode=0o700)
helper=root/'scripts/continuity_monitor.py';helper.write_text(DUMMY);helper.chmod(0o600)
log=work/'continuity-monitor-launch.log'
old='nohup sudo -n python3 '+shlex.quote(str(helper))+' gnb smoke --seconds 10 > '+shlex.quote(str(log))+' 2>&1 < /dev/null & echo $!'
failed=subprocess.run(['sudo','-n','-u','yuzhuo','sh','-c',old],text=True,capture_output=True,timeout=5)
assert failed.returncode==0 and not log.exists() and 'Permission denied' in failed.stderr
v=dict(root=str(root),role='gnb',case='smoke',seconds=10,helper_sha256=hashlib.sha256(helper.read_bytes()).hexdigest())
output=io.StringIO();ns={'v':v,'json':json,'scratch_root':scratch_root}
with contextlib.redirect_stdout(output):exec(compile(LAUNCH_TEST,'<actual-LAUNCH-scratch-root>','exec'),ns)
launch=json.loads(output.getvalue());status=ns['process'].wait(timeout=5)
assert status==0
result=json.loads((work/'smoke-result.json').read_text())
assert result['uid']==0 and result['cwd']==str(work) and result['dummy_only'] is True
assert result['argv']==[str(helper),'gnb','smoke','--seconds','10']
assert launch['pid']==ns['process'].pid and launch['command']==[sys.executable,str(helper),'gnb','smoke','--seconds','10']
assert stat.S_IMODE(log.stat().st_mode)==0o600 and stat.S_IMODE(work.stat().st_mode)==0o700
assert log.stat().st_uid==0 and work.stat().st_uid==0
before=log.read_bytes();rejected=False
try:exec(compile(LAUNCH_TEST,'<duplicate-refused>','exec'),{'v':v,'json':json,'scratch_root':scratch_root})
except AssertionError:rejected=True
assert rejected and log.read_bytes()==before
second=root/'private/changed';second.mkdir(mode=0o700)
bad={**v,'case':'changed','helper_sha256':'0'*64};changed_refused=False
try:exec(compile(LAUNCH_TEST,'<changed-helper-refused>','exec'),{'v':bad,'json':json,'scratch_root':scratch_root})
except AssertionError:changed_refused=True
assert changed_refused and not (second/'continuity-monitor-launch.log').exists()
print(json.dumps({'passed':True,'scratch_root':scratch_root,'old_masked_permission_failure':True,
 'new_dummy_exit':status,'new_launch':launch,'dummy_result':result,'work_uid':work.stat().st_uid,
 'work_mode':oct(stat.S_IMODE(work.stat().st_mode)),'log_uid':log.stat().st_uid,
 'log_mode':oct(stat.S_IMODE(log.stat().st_mode)),'existing_log_refused':rejected,
 'changed_helper_refused':changed_refused,'production_modified':False,'RF_started':False,
 'scope':'Exact structured launch with only fixed root expression substituted into a new root-owned temporary tree; helper is a 0.2s non-RF dummy, not production monitor.'}))
'''
    code='DUMMY='+repr(dummy)+'\nLAUNCH_TEST='+repr(launch)+'\n'+remote
    client=connect('gnb')
    try:
        _,out,err=client.exec_command('sudo -n python3 -B -c '+shlex.quote(code),timeout=30)
        stdout=out.read().decode();stderr=err.read().decode();status=out.channel.recv_exit_status()
    finally:client.close()
    result={'role':'gnb','exit':status,'stderr':stderr,'launcher_sha256':hashlib.sha256((ROOT/'continuity_launch.py').read_bytes()).hexdigest(),
            'result':json.loads(stdout) if status==0 else {'failure_output':stdout},'UE_connected':False}
    target=Path(__file__).with_name('continuity-launch-root0700-smoke.json')
    target.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))
    assert status==0 and result['result']['passed']
if __name__=='__main__':main()
