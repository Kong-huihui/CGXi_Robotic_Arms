"""Authorized independent UE scratch compile/selftests; never starts EAL/RF."""
from pathlib import Path
import argparse,base64,hashlib,json,shlex,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT))
from remote_ops import run

registration=json.loads((ROOT/'audit_validity_20261114/iq-capture-scratch-build.json').read_text())
assets={leaf:base64.b64encode((HERE/leaf).read_bytes()).decode() for leaf in ['ue_iq_capture_mbuf.c','raw_mbuf_evidence.h']}
script=r'''
from pathlib import Path
import base64,hashlib,json,os,shutil,subprocess
registration=REGISTRATION
R=Path('/home/kong/fix_oran/hardware_migration_20261113');old=Path(registration['stage']);stage=R/'private/iq-capture-mbuf-v1'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def no_radio():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   comm=(p/'comm').read_text().strip()
   assert comm not in ('nr-softmodem','nr-uesoftmodem') and not comm.startswith('ue_iq_capture'),'Radio/probe active'
  except (FileNotFoundError,ProcessLookupError,PermissionError):pass
no_radio()
protected=[Path(p) for p in registration['protected_sha256']]+[Path(registration['executable'])]
before={str(p):sha(p) for p in protected}
assert sha(Path(registration['executable']))==registration['executable_sha256']
assert before[str(R/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so')]=='60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60'
stage.mkdir(mode=0o700,exist_ok=False)
shutil.copytree(old/'include',stage/'include');shutil.copy2(old/'iq_probe_plan.h',stage/'iq_probe_plan.h')
for leaf,data in ASSETS.items():(stage/leaf).write_bytes(base64.b64decode(data))
env=dict(os.environ,LD_LIBRARY_PATH=str(R/'deps-haswell/lib')+':'+str(R/'driver-source/dpdkrf_v4/linux_drv/OAI_IF')+':'+str(R/'deps/lib'),ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1')
base=[x.replace(str(old),str(stage)).replace('ue_iq_capture_current','ue_iq_capture_mbuf') for x in registration['build_command']]
results=[];tests=[]
for sanitize in [False,True]:
 cmd=base.copy()
 if sanitize:
  cmd[cmd.index('-O2')]='-O1';cmd[cmd.index('-std=gnu11'):cmd.index('-std=gnu11')]=['-fsanitize=address,undefined','-fno-omit-frame-pointer']
  cmd[cmd.index('-o')+1]+='-asan'
 exe=Path(cmd[cmd.index('-o')+1]);p=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=40)
 results.append({'sanitize':sanitize,'command':cmd,'exit':p.returncode,'stderr':p.stderr,'sha256':sha(exe) if p.returncode==0 else None})
 if p.returncode:continue
 for flag in ['--self-test','--self-test-mbuf']:
  p=subprocess.run(['taskset','-c','6,8','nice','-n','10',str(exe),flag],env=env,capture_output=True,text=True,timeout=15)
  tests.append({'sanitize':sanitize,'flag':flag,'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr})
no_radio();after={str(p):sha(p) for p in protected};assert before==after
exe=stage/'ue_iq_capture_mbuf'
relocs=subprocess.check_output(['readelf','-r',str(exe)],text=True)
assert not any('COPY' in l and any(n in l for n in ['ue_rxgen','gDpdkBuf']) for l in relocs.splitlines())
ldd=subprocess.check_output(['ldd',str(exe)],env=env,text=True);assert 'not found' not in ldd
out={'stage':str(stage),'executable':str(exe),'executable_sha256':sha(exe),'builds':results,'tests':tests,
 'all_passed':len(tests)==4 and all(x['exit']==0 for x in results+tests),'protected_unchanged':True,'protected_sha256':after,
 'source_sha256':{leaf:sha(stage/leaf) for leaf in ASSETS},'ldd':ldd,'EAL_started':False,'RF_started':False,'control_sent':False,
 'example_argv':[str(exe),'--rf-plan','n78-80mhz-334938-20261114','--raw-mbuf-evidence','--','-l','2,4,12','--main-lcore','2','-a','0000:06:00.0','-a','0000:06:00.1','--file-prefix','iqcheck','--socket-mem','3072','--force-max-simd-bitwidth=256'],
 'sanitize_scope':'Instrumented independent probe only; unchanged lower/DPDK DSOs are not instrumented. Leak checking disabled.'}
(stage/'build-manifest.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(out))
'''.replace('REGISTRATION',repr(registration)).replace('ASSETS',repr(assets))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args()
    if not a.execute:print(json.dumps({'scope':'plan only','stage':'private/iq-capture-mbuf-v1','EAL_RF':False}));raise SystemExit()
    result=run('ue','sudo -n python3 -c '+shlex.quote(script),100)
    if result.get('exit')==0:result=json.loads(result['stdout'])
    (HERE/'scratch-build.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('protected_sha256','builds','ldd','example_argv')}))
