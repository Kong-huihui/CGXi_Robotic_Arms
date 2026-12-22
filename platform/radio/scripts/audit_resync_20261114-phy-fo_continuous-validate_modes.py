from pathlib import Path
import json,sys,shlex
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect
stage=json.loads((HERE/'scratch-test-results.json').read_text())['stage']
code='''import json,os,resource,subprocess,sys
stage=sys.argv[1];rows=[]
def nocore():resource.setrlimit(resource.RLIMIT_CORE,(0,0))
for mode in [None,'','0','1','2','-1','true','1 ',' 1','01']:
 env=dict(os.environ);env.pop('OAI_FO_PHASE_CONTINUOUS',None)
 if mode is not None:env['OAI_FO_PHASE_CONTINUOUS']=mode
 p=subprocess.run(['nice','-n','15','taskset','-c','2',stage+'/fixture-normal'],env=env,text=True,capture_output=True,timeout=30,preexec_fn=nocore)
 valid=mode in [None,'','0','1'];passed=(p.returncode==0 if valid else p.returncode!=0 and 'OAI_FO_PHASE_CONTINUOUS must be' in p.stderr)
 rows.append(dict(mode=mode,returncode=p.returncode,passed=passed,initialization_log_count=p.stderr.count('FO_PHASE_CONTINUOUS_INIT')))
bench=[]
for i in range(5):
 p=subprocess.run(['nice','-n','15','taskset','-c','2',stage+'/fixture-normal','benchmark'],env=dict(os.environ,OAI_FO_PHASE_CONTINUOUS='1'),text=True,capture_output=True,timeout=30)
 assert p.returncode==0;bench.append(json.loads(p.stdout))
print(json.dumps(dict(mode_tests=rows,benchmark_repeats=bench,all_passed=all(r['passed'] for r in rows))))
'''
c=connect('vendor_gnb')
try:
 _,o,e=c.exec_command(shlex.join(['python3','-c',code,stage]),timeout=120);out=o.read().decode();err=e.read().decode();rc=o.channel.recv_exit_status();assert rc==0,(rc,err)
 result=json.loads(out);result.update(RF=False,ownUE_connected=False)
 (HERE/'mode-tests.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({'all_passed':result['all_passed'],'mode_cases':len(result['mode_tests'])}))
finally:c.close()
