"""Compile private UE adapter + software-only ASAN model. Never install/run RF."""
import argparse,base64,hashlib,json,shlex,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parent;sys.path.insert(0,str(ROOT))
from remote_ops import run
STAGE='/home/kong/fix_oran/hardware_migration_20261113/private/ue-prach-tx-capture-v1'
SCRIPT=r'''
from pathlib import Path
import base64,hashlib,json,os,shlex,subprocess,time
R=Path('/home/kong/fix_oran/hardware_migration_20261113');B=R/'ran/build-dpdkrf';A=R/'ran/radio/DPDKRF';D=R/'driver-source/dpdkrf_v4/linux_drv';stage=Path(STAGE)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def no_radio():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   if (p/'comm').read_text().strip() in ('nr-softmodem','nr-uesoftmodem'):raise RuntimeError('RF process active')
  except (FileNotFoundError,PermissionError,ProcessLookupError):pass
no_radio()
protected=[A/'dpdkrf_oai.c',B/'nr-uesoftmodem',B/'liboai_dpdkrfdevif.so',B/'libdfts.so',B/'libldpc.so',D/'OAI_IF/libdpdkrf.so']
before={str(p):sha(p) for p in protected}
assert before[str(A/'dpdkrf_oai.c')]=='2f9d29a3d5e498d73f67b0aa7151c2ea56030b50e713d044a0b7b69e6a3ea817'
assert before[str(D/'OAI_IF/libdpdkrf.so')]=='60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60'
stage.mkdir(mode=0o700,exist_ok=False)
try:
 for name,data in ASSETS.items():(stage/name).write_bytes(base64.b64decode(data))
 commands=json.loads((stage/'build-commands.json').read_text());assert len(commands)==2
 cc=shlex.split(commands[0]);link=shlex.split(commands[1].split('&&')[1]);assert cc[0]=='/usr/bin/cc' and link[0]=='/usr/bin/cc'
 obj0='radio/DPDKRF/CMakeFiles/oai_dpdkrfdevif.dir/dpdkrf_oai.c.o'
 cc[cc.index('-c')+1]=str(stage/'dpdkrf_oai.c');cc[cc.index('-o')+1]=str(stage/'adapter.o')
 cc[cc.index('-MF')+1]=str(stage/'adapter.o.d');cc[cc.index('-MT')+1]=str(stage/'adapter.o')
 cc+=['-I'+str(stage)]
 link[link.index('-o')+1]=str(stage/'liboai_dpdkrfdevif.so');link[link.index(obj0)]=str(stage/'adapter.o')
 link.insert(1,'-L'+str(D/'OAI_IF'))
 # Same original build command, but DPDK DSOs resolve explicitly to Haswell.
 link=[x.replace(str(R/'deps/lib/librte_'),str(R/'deps-haswell/lib/librte_')) for x in link]
 env=dict(os.environ,LD_LIBRARY_PATH=str(B)+':'+str(R/'deps-haswell/lib')+':'+str(D/'OAI_IF')+':'+str(R/'deps/lib'))
 env.pop('DPDKRF_UE_TX_CAPTURE_DIR',None)
 prefix=['taskset','-c','6,8','nice','-n','10'];executed=[]
 def execute(cmd,name):
  no_radio();executed.append(prefix+cmd)
  p=subprocess.run(prefix+cmd,cwd=B,env=env,text=True,capture_output=True,timeout=90)
  (stage/(name+'.log')).write_text(p.stdout+p.stderr)
  if p.returncode:raise RuntimeError(name+' failed '+str(p.returncode)+' '+(p.stdout+p.stderr)[-4000:])
  return p.stdout.strip()
 execute(cc,'compile');execute(link,'link')
 model=stage/'capture_model_test'
 execute(['cc','-std=gnu11','-O1','-g','-fno-omit-frame-pointer','-fsanitize=address,undefined','-I'+str(stage),str(stage/'capture_model_test.c'),'-o',str(model),'-pthread'],'model-build')
 env['ASAN_OPTIONS']='detect_leaks=0:abort_on_error=1';env['UBSAN_OPTIONS']='halt_on_error=1'
 model_result=execute([str(model)],'model-run')
 symbols=subprocess.check_output(['nm','-D','--defined-only',str(stage/'liboai_dpdkrfdevif.so')],text=True)
 assert ' device_init' in symbols and ' test_dpdkrf_write' in symbols
 ldd=subprocess.check_output(['ldd',str(stage/'liboai_dpdkrfdevif.so')],env=env,text=True)
 (stage/'ldd.txt').write_text(ldd);assert 'not found' not in ldd and str(D/'OAI_IF/libdpdkrf.so') in ldd
 for line in ldd.splitlines():
  if 'librte_' in line:assert str(R/'deps-haswell/lib') in line,line
 (stage/'liboai_device.so').symlink_to('liboai_dpdkrfdevif.so')
 no_radio();after={str(p):sha(p) for p in protected};assert before==after
 result={'stage':str(stage),'adapter':str(stage/'liboai_dpdkrfdevif.so'),'adapter_sha256':sha(stage/'liboai_dpdkrfdevif.so'),'protected_before':before,'protected_after':after,'protected_unchanged':True,'source_sha256':{p.name:sha(p) for p in stage.iterdir() if p.suffix in ('.c','.h')},'commands':executed,'model_result':model_result,'RF_started':False,'EAL_started':False,'installed':False,'time_unix':time.time()}
 (stage/'build-manifest.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
finally:
 after={str(p):sha(p) for p in protected}
 (stage/'protected-finally.json').write_text(json.dumps({'before':before,'after':after,'unchanged':before==after},indent=2)+'\n')
 assert before==after,'Protected file changed; RF restart forbidden'
'''
def assets():
    p=HERE/'prach_capture_candidate';b=HERE/'source/prach_capture_baseline'
    d={n:(p/n).read_bytes() for n in ['dpdkrf_oai.c','vendor_rf_ue_tx_capture.h','capture_model_test.c']}
    d.update({f.name:f.read_bytes() for f in (b/'adapter').glob('*.h')})
    d['build-commands.json']=(b/'build-commands.json').read_bytes();return d
def main():
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args();d=assets()
    script=SCRIPT.replace('ASSETS',repr({n:base64.b64encode(v).decode() for n,v in d.items()})).replace('Path(STAGE)','Path('+repr(STAGE)+')');compile(script,'<remote-build>','exec')
    if not a.execute:print(json.dumps({'mode':'plan','stage':STAGE,'files':{n:hashlib.sha256(v).hexdigest() for n,v in d.items()},'RF':False,'install':False},indent=2));return
    result=run('ue','sudo -n python3 -c '+shlex.quote(script),180)
    if result.get('exit')!=0:
        (HERE/'ue-tx-capture-build-failure.json').write_text(json.dumps(result,indent=2));print(result);raise SystemExit(1)
    record=json.loads(result['stdout']);(HERE/'ue-tx-capture-build.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps({k:record[k] for k in ['stage','adapter','adapter_sha256','model_result','protected_unchanged','RF_started','installed']},indent=2))
if __name__=='__main__':main()
