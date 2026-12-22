"""Isolated paired adapter/lower observation build; no installation or RF."""
import argparse,base64,hashlib,json,shlex,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE.parent))
from remote_ops import connect
STAGE='/home/kong/fix_oran/hardware_migration_20261113/private/ue-prach-nic-capture-v1'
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
no_radio();protected=[A/'dpdkrf_oai.c',B/'nr-uesoftmodem',B/'liboai_dpdkrfdevif.so',B/'libdfts.so',B/'libldpc.so',D/'OAI_IF/libdpdkrf.so',D/'dpdkrf_lib.c',D/'OAI_IF/oai_if.c',D/'drv_if.c']
before={str(p):sha(p) for p in protected}
assert before[str(B/'liboai_dpdkrfdevif.so')]=='e665a0096baff8a1d4160769796fd9e74978343903cb7735d47a1b68bafa17db'
assert before[str(D/'OAI_IF/libdpdkrf.so')]=='60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60'
assert before[str(D/'dpdkrf_lib.c')]=='cce663819712ad8c74dba8a39fb62a6efedaea5ecf46bc5c0c3d18126a333dac'
stage.mkdir(mode=0o700,exist_ok=False)
try:
 for name,data in ASSETS.items():
  f=stage/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(base64.b64decode(data))
 env=dict(os.environ,PKG_CONFIG_PATH=str(R/'deps-haswell/lib/pkgconfig'),LD_LIBRARY_PATH=str(stage)+':'+str(R/'deps-haswell/lib')+':'+str(B)+':'+str(D/'OAI_IF')+':'+str(R/'deps/lib'))
 for key in ('DPDKRF_UE_TX_CAPTURE_DIR','DPDKRF_UE_NIC_CAPTURE_DIR'):env.pop(key,None)
 prefix=['taskset','-c','6,8','nice','-n','10'];executed=[]
 def execute(cmd,name):
  no_radio();executed.append(prefix+cmd)
  p=subprocess.run(prefix+cmd,cwd=B,env=env,text=True,capture_output=True,timeout=90)
  (stage/(name+'.log')).write_text(p.stdout+p.stderr)
  if p.returncode:raise RuntimeError(name+' failed '+str(p.returncode)+' '+(p.stdout+p.stderr)[-4000:])
  return p.stdout.strip()
 flags=shlex.split(subprocess.check_output(['pkg-config','--cflags','--libs','libdpdk'],env=env,text=True));src=stage/'lower'
 lower=stage/'libdpdkrf.so'
 execute(['cc','-std=gnu11','-O2','-fPIC','-shared','-DALLOW_EXPERIMENTAL_API','-I'+str(src),str(src/'dpdkrf_lib.c'),str(src/'drv_if.c'),str(src/'dpdkrf.c'),str(src/'OAI_IF/oai_if.c'),'-o',str(lower)]+flags+['-march=haswell','-lm','-pthread'],'lower-build')
 commands=json.loads((stage/'build-commands.json').read_text());assert len(commands)==2
 cc=shlex.split(commands[0]);link=shlex.split(commands[1].split('&&')[1]);obj0='radio/DPDKRF/CMakeFiles/oai_dpdkrfdevif.dir/dpdkrf_oai.c.o'
 cc[cc.index('-c')+1]=str(stage/'adapter/dpdkrf_oai.c');cc[cc.index('-o')+1]=str(stage/'adapter.o');cc[cc.index('-MF')+1]=str(stage/'adapter.o.d');cc[cc.index('-MT')+1]=str(stage/'adapter.o');cc+=['-I'+str(stage/'adapter')]
 link[link.index('-o')+1]=str(stage/'liboai_dpdkrfdevif.so');link[link.index(obj0)]=str(stage/'adapter.o');link.insert(1,'-L'+str(stage))
 link=[x.replace(str(R/'deps/lib/librte_'),str(R/'deps-haswell/lib/librte_')) for x in link]
 execute(cc,'adapter-compile');execute(link,'adapter-link')
 model=stage/'nic_capture_model_test'
 execute(['cc','-std=gnu11','-O1','-g','-fno-omit-frame-pointer','-fsanitize=address,undefined','-I'+str(stage),str(stage/'nic_capture_model_test.c'),'-o',str(model)],'model-build')
 env['ASAN_OPTIONS']='detect_leaks=0:abort_on_error=1';env['UBSAN_OPTIONS']='halt_on_error=1'
 model_result=execute([str(model)],'model-run')
 symbols=subprocess.check_output(['nm','-D','--defined-only',str(lower)],text=True);assert ' dpdkrf_nic_tx_watch' in symbols and ' dpdkrf_ue_control_barrier' in symbols
 for name in ['libdpdkrf.so','liboai_dpdkrfdevif.so']:
  ldd=subprocess.check_output(['ldd',str(stage/name)],env=env,text=True);(stage/(name+'.ldd')).write_text(ldd);assert 'not found' not in ldd
  if name.startswith('liboai'):assert str(lower) in ldd
  for line in ldd.splitlines():
   if 'librte_' in line:assert str(R/'deps-haswell/lib') in line
 test_code='import ctypes; p=ctypes.CDLL('+repr(str(lower))+',mode=ctypes.RTLD_GLOBAL); f=p.dpdkrf_nic_tx_watch; f.argtypes=[ctypes.c_uint64,ctypes.c_uint]; f.restype=ctypes.c_int; assert f(12000000000000,61440)==-1; print("PASS cold lower dlopen/export with capture env absent; no EAL")'
 load_result=execute(['python3','-c',test_code],'lower-load-test')
 (stage/'liboai_device.so').symlink_to('liboai_dpdkrfdevif.so')
 after={str(p):sha(p) for p in protected};assert before==after;no_radio()
 result={'stage':str(stage),'adapter':str(stage/'liboai_dpdkrfdevif.so'),'adapter_sha256':sha(stage/'liboai_dpdkrfdevif.so'),'lower':str(lower),'lower_sha256':sha(lower),'protected_before':before,'protected_after':after,'protected_unchanged':True,'model_result':model_result,'load_result':load_result,'commands':executed,'source_sha256':{str(p.relative_to(stage)):sha(p) for p in stage.rglob('*') if p.suffix in ('.c','.h')},'RF_started':False,'EAL_started':False,'installed':False,'time_unix':time.time()}
 (stage/'build-manifest.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
finally:
 after={str(p):sha(p) for p in protected};(stage/'protected-finally.json').write_text(json.dumps({'before':before,'after':after,'unchanged':before==after},indent=2)+'\n');assert before==after,'Protected file changed; RF restart forbidden'
'''
def assets():
    out=HERE/'prach_nic_capture_candidate';files={p.relative_to(out).as_posix().removeprefix('private/'):p.read_bytes() for p in out.rglob('*') if p.is_file() and p.suffix in ('.c','.h')}
    files['build-commands.json']=(HERE/'source/prach_capture_baseline/build-commands.json').read_bytes();return files
def main():
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args();d=assets()
    script=SCRIPT.replace('ASSETS',repr({k:base64.b64encode(v).decode() for k,v in d.items()})).replace('Path(STAGE)','Path('+repr(STAGE)+')');compile(script,'<remote>','exec')
    if not a.execute:print(json.dumps({'mode':'plan','stage':STAGE,'files':{k:hashlib.sha256(v).hexdigest() for k,v in d.items()},'RF':False,'install':False},indent=2));return
    client=connect('ue')
    try:
        stdin,stdout,stderr=client.exec_command('sudo -n python3 -',timeout=180)
        stdin.write(script);stdin.flush();stdin.channel.shutdown_write()
        out=stdout.read().decode();err=stderr.read().decode();code=stdout.channel.recv_exit_status()
        r={'host':'ue','exit':code,'stdout':out,'stderr':err}
    finally:client.close()
    if r.get('exit')!=0:(HERE/'ue-nic-capture-build-failure.json').write_text(json.dumps(r,indent=2));print(r);raise SystemExit(1)
    d=json.loads(r['stdout']);(HERE/'ue-nic-capture-build.json').write_text(json.dumps(d,indent=2)+'\n');print(json.dumps({k:d[k] for k in ['stage','adapter_sha256','lower_sha256','protected_unchanged','model_result','load_result','installed','RF_started']},indent=2))
if __name__=='__main__':main()
