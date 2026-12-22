"""Parent-authorized RF-off UE paired-layout deployment. Never starts RF."""
from pathlib import Path
import base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect
base=Path(__file__).resolve().parents[1];root='/home/kong/fix_oran/hardware_migration_20261113'
compat=json.loads((base/'audit_vendor_rf/ue_paired_reliable_compatibility.json').read_text())
previous=json.loads((base/'audit_vendor_rf/ue_control_deployment_result.json').read_text())['result']
script=r'''
from pathlib import Path
import subprocess,os,hashlib,json,shutil
root=Path(ROOT);expected=EXPECTED;previous=PREVIOUS
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def no_rf():
 found=[]
 for p in Path('/proc').glob('[0-9]*'):
  try:
   exe=Path(os.readlink(p/'exe'))
   if exe.name in ['nr-uesoftmodem','nr-softmodem','lte-softmodem','lte-uesoftmodem']:found.append(str(p)+':'+str(exe))
  except OSError:pass
 assert not found,found
no_rf()
libroot=root/'driver-source/dpdkrf_v4/linux_drv';driver=libroot/'OAI_IF/libdpdkrf.so';build=root/'ran/build-dpdkrf'
targets={'oai_if.c':libroot/'OAI_IF/oai_if.c','dpdkrf_lib.c':libroot/'dpdkrf_lib.c'}
for name,path in targets.items():assert sha(path)==expected[name]['before_sha256'],str(path)
assert sha(driver)==previous['binary_after'][str(driver)]
protected=[p for p in build.iterdir() if p.is_file() and (p.suffix=='.so' or p.name=='nr-uesoftmodem')]
protected += [root/'ran/openair1/PHY/impl_defs_top.h',root/'ran/radio/DPDKRF/dpdkrf_oai.c',libroot/'drv_if.c',libroot/'vendor_rf_ue_control.h']
before={str(p):sha(p) for p in protected}
backup=root/'backup/ue-paired-tx-binaries-before';backup.mkdir(exist_ok=False)
shutil.copy2(driver,backup/'libdpdkrf.so')
result={'RF_started':False,'backup':str(backup),'baseline_tx_mode':'burst','binary_before':{str(driver):sha(driver)},'protected_before':before}
(backup/'manifest-before.json').write_text(json.dumps(result,indent=2))
r=subprocess.run(['python3',str(root/'scripts/patch_ue_tx_layout.py')],capture_output=True,text=True)
assert r.returncode==0,r.stderr
for name,path in targets.items():assert sha(path)==expected[name]['after_sha256'],str(path)
env=os.environ.copy();env['PKG_CONFIG_PATH']=str(root/'deps-haswell/lib/pkgconfig')
no_rf();log=backup/'driver-build.log'
with log.open('w') as f:r=subprocess.run(['taskset','-c','6,8','nice','-n','10','make','-B','-C',str(driver.parent),'libdpdkrf.so'],stdout=f,stderr=subprocess.STDOUT,env=env)
result['build']={'path':str(log),'exit':r.returncode}
if r.returncode:
 result['failure']='lower driver build failed';(backup/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result));raise SystemExit(r.returncode)
symbols=subprocess.check_output(['nm','-D','--defined-only',str(driver)],text=True)
assert ' dpdkrf_ue_control_barrier' in symbols and ' dpdkrf_ue_aligned_tx_enabled' in symbols
after={str(p):sha(p) for p in protected};assert before==after
runtime_env=os.environ.copy();runtime_env['LD_LIBRARY_PATH']=':'.join(map(str,[build,root/'deps-haswell/lib',driver.parent,root/'deps/lib']))
ldd=subprocess.check_output(['ldd',str(build/'liboai_dpdkrfdevif.so')],env=runtime_env,text=True)
assert 'not found' not in ldd and str(driver) in ldd
assert (build/'liboai_device.so').is_symlink() and (build/'liboai_device.so').resolve()==(build/'liboai_dpdkrfdevif.so').resolve()
no_rf()
result.update({'status':'paired_default_off_built_RF_off','binary_after':{str(driver):sha(driver)},'source_sha':{str(p):sha(p) for p in targets.values()},'helper_sha':sha(libroot/'vendor_rf_ue_tx_layout.h'),'protected_after':after,'protected_unchanged':before==after,'exports':[x for x in symbols.splitlines() if ' dpdkrf_ue_control_barrier' in x or ' dpdkrf_ue_aligned_tx_enabled' in x],'ldd':ldd})
(backup/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
'''.replace('ROOT',repr(root)).replace('EXPECTED',repr(compat['files'])).replace('PREVIOUS',repr(previous))
c=connect('ue');s=c.open_sftp()
for name in ['patch_ue_tx_layout.py','vendor_rf_ue_tx_layout.h']:
 with s.open(root+'/scripts/'+name,'wb') as f:f.write((base/name).read_bytes())
s.close();payload=base64.b64encode(script.encode()).decode()
_,stdout,stderr=c.exec_command("sudo -n python3 -c 'import base64;exec(base64.b64decode(\""+payload+"\"))'",timeout=180)
out=stdout.read().decode(errors='replace');err=stderr.read().decode(errors='replace');code=stdout.channel.recv_exit_status();c.close()
record={'exit':code,'stderr':err}
try:record['result']=json.loads(out)
except Exception:record['stdout']=out
(base/'audit_vendor_rf/ue_paired_reliable_deployment_result.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
print(json.dumps(record,indent=2));raise SystemExit(code)
