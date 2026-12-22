"""Compile isolated normal51 candidate and software-only tests; never run EAL."""
import argparse,base64,hashlib,json,shlex,sys,textwrap
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parent;sys.path.insert(0,str(ROOT))
from remote_ops import run

SCRIPT=r'''
from pathlib import Path
import base64,hashlib,json,os,re,shlex,shutil,subprocess,time
R=Path('/home/kong/fix_oran/hardware_migration_20261113');D=R/'driver-source/dpdkrf_v4/linux_drv';B=R/'ran/build-dpdkrf'
stage=R/'private/ue-normal-once-v1'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def no_radio():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   if (p/'comm').read_text().strip() in ('nr-softmodem','nr-uesoftmodem'):raise RuntimeError('radio process active')
  except (FileNotFoundError,PermissionError,ProcessLookupError):pass
no_radio()
rels=['dpdkrf_lib.c','dpdkrf_lib.h','drv_if.c','dpdkrf.c','vendor_rf_ue_control.h','vendor_rf_ue_tx_layout.h','vendor_rf_ue_rx_generation.h','OAI_IF/oai_if.c','OAI_IF/dpdkrf_if.h','OAI_IF/udp_server.h']
protected=[D/p for p in rels]+[D/'OAI_IF/libdpdkrf.so',B/'nr-uesoftmodem',B/'liboai_dpdkrfdevif.so',B/'libldpc.so',B/'libdfts.so']
before={str(p):sha(p) for p in protected}
assert before[str(D/'OAI_IF/libdpdkrf.so')]=='60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60'
assert before[str(D/'vendor_rf_ue_control.h')]=='25d0323465f39969e209242fb03f4ef922ee5088984b1ea925af8fb4c00d521c'
assert before[str(D/'drv_if.c')]=='0012f526c27e34c561f7a39d927bc4eab1bea60445dd5fe37ce69f043dd94861'
stage.mkdir(mode=0o700,exist_ok=False)
src=stage/'source';(src/'OAI_IF').mkdir(parents=True)
for rel in rels:shutil.copy2(D/rel,src/rel)
for name,data in ASSETS.items():(stage/name).write_bytes(base64.b64decode(data))
shutil.copy2(stage/'vendor_rf_ue_control.h',src/'vendor_rf_ue_control.h')
env=dict(os.environ,PKG_CONFIG_PATH=str(R/'deps-haswell/lib/pkgconfig'),LD_LIBRARY_PATH=str(R/'deps-haswell/lib')+':'+str(stage)+':'+str(R/'deps/lib'))
flags=shlex.split(subprocess.check_output(['pkg-config','--cflags','--libs','libdpdk'],env=env,text=True))
commands=[]
def execute(cmd,name,timeout=60):
 no_radio();commands.append(cmd)
 p=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=timeout)
 (stage/(name+'.log')).write_text(p.stdout+p.stderr)
 if p.returncode:raise RuntimeError(name+' failed '+str(p.returncode)+' '+(p.stdout+p.stderr)[-5000:])
 return p.stdout.strip()
prefix=['taskset','-c','6,8','nice','-n','10']
lower=stage/'libdpdkrf.so'
execute(prefix+['cc','-std=gnu11','-O2','-march=haswell','-fPIC','-shared','-DALLOW_EXPERIMENTAL_API','-I'+str(src),str(src/'dpdkrf_lib.c'),str(src/'drv_if.c'),str(src/'dpdkrf.c'),str(src/'OAI_IF/oai_if.c'),'-o',str(lower)]+flags+['-lm','-pthread'],'lower-build')
symbols=subprocess.check_output(['nm','-D','--defined-only',str(lower)],text=True)
assert ' dpdkrf_probe_normal_counters' in symbols and ' dpdkrf_ue_control_barrier' in symbols
exe=stage/'ue_normal_once_probe'
execute(prefix+['cc','-std=gnu11','-O2','-fPIC','-march=haswell','-Werror=implicit-function-declaration','-I'+str(src),str(stage/'ue_normal_once_probe.c'),'-o',str(exe),'-L'+str(stage),'-Wl,-rpath,'+env['LD_LIBRARY_PATH'],'-ldpdkrf']+flags+['-lm','-pthread'],'probe-build')
model=stage/'control_model_test'
execute(prefix+['cc','-std=gnu11','-O1','-g','-fno-omit-frame-pointer','-fsanitize=address,undefined','-I'+str(src),str(stage/'control_model_test.c'),'-o',str(model),'-pthread'],'model-build')
env['ASAN_OPTIONS']='detect_leaks=0:abort_on_error=1';env['UBSAN_OPTIONS']='halt_on_error=1'
model_result=execute(prefix+[str(model)],'model-test',20)
selftest=execute(prefix+[str(exe),'--self-test'],'probe-self-test',15)
ldd=subprocess.check_output(['ldd',str(exe)],env=env,text=True)
assert 'not found' not in ldd and str(lower) in ldd
deps={}
for line in ldd.splitlines():
 m=re.search(r'=> (/[^ ]+)',line)
 if m:
  q=Path(m.group(1));deps[str(q)]=sha(q)
  if q.name.startswith('librte_'):assert str(R/'deps-haswell/lib')+'/' in str(q),str(q)
relocs=subprocess.check_output(['readelf','-r',str(exe)],text=True)
assert not any('COPY' in l and any(n in l for n in ['gDpdk','lastFrame','g_frame','g_packs','ue_rxgen']) for l in relocs.splitlines())
after={str(p):sha(p) for p in protected};assert before==after,'protected changes';no_radio()
result={'stage':str(stage),'executable':str(exe),'executable_sha256':sha(exe),'private_lower':str(lower),'private_lower_sha256':sha(lower),'build_commands':commands,'selftest':selftest,'model_test':model_result,'deps':deps,'protected_unchanged':True,'protected_sha256':after,'source_sha256':{str(p.relative_to(stage)):sha(p) for p in stage.rglob('*') if p.is_file() and p.suffix in ('.c','.h')},'EAL_started':False,'RF_started':False,'control_sent':False,'time_unix':time.time()}
(stage/'build-manifest.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
'''
def assets():
 p=HERE/'normal_once_candidate'
 return {n:(p/n).read_bytes() for n in ('vendor_rf_ue_control.h','ue_normal_once_probe.c','control_model_test.c')}
def payload(files):
 # Future rebuild failures also record protected-file hashes. This does not
 # change the already sealed v1 binary or its original command receipt.
 prefix,body=SCRIPT.split('stage.mkdir(mode=0o700,exist_ok=False)',1)
 body='stage.mkdir(mode=0o700,exist_ok=False)'+body
 guarded=prefix+'\ntry:\n'+textwrap.indent(body,' ')+'\nfinally:\n'
 guarded+=' after_failure={str(p):sha(p) if p.exists() else None for p in protected}\n'
 guarded+=' if stage.exists():\n  (stage/"protected-finally.json").write_text(json.dumps({"before":before,"after":after_failure,"unchanged":before==after_failure},indent=2)+"\\n")\n'
 guarded+=' assert before==after_failure,"protected files changed; RF restart forbidden"\n'
 return guarded.replace('ASSETS',repr({k:base64.b64encode(v).decode() for k,v in files.items()}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args();files=assets()
 script=payload(files);compile(script,'<guarded-remote>','exec')
 if not a.execute:
  print(json.dumps({'mode':'plan','scratch':'/home/kong/fix_oran/hardware_migration_20261113/private/ue-normal-once-v1','files':{k:hashlib.sha256(v).hexdigest() for k,v in files.items()},'software_tests_only':True,'EAL_or_controls':False}));raise SystemExit()
 r=run('ue','sudo -n python3 -c '+shlex.quote(script),150)
 out=HERE/'normal-once-scratch-build.json'
 if r.get('exit')!=0:out.write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8');print(r);raise SystemExit(1)
 d=json.loads(r['stdout']);out.write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({k:d[k] for k in ('stage','executable','executable_sha256','private_lower','private_lower_sha256','selftest','model_test','protected_unchanged','EAL_started','RF_started','control_sent')}))
