"""Run bounded source-derived tests in an idle supplier scratch directory."""
from pathlib import Path
import hashlib,json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect
ROOT=Path(__file__).resolve().parent
work='/home/oi/fix_oran_audit/tx_zero_cache_selftest_'+str(time.time_ns())
c=connect('vendor_gnb')
try:
 s=c.open_sftp();s.mkdir(work)
 hashes={}
 for name in ['tx_zero_cache_harness.c','vendor_rf_tx_zero_cache.h']:
  b=(ROOT/name).read_bytes();hashes[name]=hashlib.sha256(b).hexdigest()
  with s.file(work+'/'+name,'wb') as f:f.write(b)
 s.close()
 script=r'''
import json,os,subprocess,time
os.sched_setaffinity(0,{0});os.nice(19)
checks=[]
def run(args,env=None,want=0):
 t=time.monotonic();r=subprocess.run(args,capture_output=True,text=True,timeout=35,env=env)
 d={'argv':args,'exit':r.returncode,'expected_exit':want,'stdout':r.stdout,'stderr':r.stderr,'seconds':time.monotonic()-t}
 checks.append(d)
 if r.returncode!=want:raise RuntimeError(d)
try:
 run(['gcc','-std=c11','-O2','-Wall','-Wextra','tx_zero_cache_harness.c','-o','test'])
 run(['./test'])
 run(['gcc','-std=c11','-O1','-g','-Wall','-Wextra','-fsanitize=address,undefined','-fno-omit-frame-pointer','tx_zero_cache_harness.c','-o','test_san'])
 env=os.environ.copy();env['ASAN_OPTIONS']='detect_leaks=1:halt_on_error=1';env['UBSAN_OPTIONS']='halt_on_error=1:print_stacktrace=1'
 run(['./test_san'],env)
 env=os.environ.copy();env['DPDKRF_GNB_TX_ZERO_CACHE']='1'
 run(['./test','--config'],env)
 run(['./test','--config-reuse'],env,1)
 run(['./test','--config-nosiso'],env,1)
 env['DPDKRF_GNB_TX_ZERO_CACHE']='garbage';run(['./test','--config'],env,1)
 env.pop('DPDKRF_GNB_TX_ZERO_CACHE');run(['./test','--config'],env,2)
 result={'status':'pass','checks':checks,'hardware_used':False,'supplier_source_changed':False,'affinity':sorted(os.sched_getaffinity(0)),'nice':os.getpriority(os.PRIO_PROCESS,0)}
except Exception as e:result={'status':'failed','error':str(e),'checks':checks}
print(json.dumps(result))
'''
 i,o,e=c.exec_command('cd '+work+' && python3 -',timeout=150)
 i.write(script);i.flush();i.channel.shutdown_write()
 out=o.read().decode();err=e.read().decode();exitcode=o.channel.recv_exit_status()
 result=json.loads(out);result.update(role='vendor_gnb',directory=work,input_hashes=hashes,remote_exit=exitcode,remote_stderr=err)
 (ROOT/'c-harness-results.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({'status':result['status'],'directory':work,'checks':[{k:v[k] for k in ['argv','exit','seconds','stderr']} for v in result['checks']]}))
finally:c.close()
