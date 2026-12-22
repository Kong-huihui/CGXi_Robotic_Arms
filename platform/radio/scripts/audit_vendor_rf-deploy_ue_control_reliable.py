"""Parent-authorized own-UE RF-off deployment; never launches radio."""
from pathlib import Path
import base64,json,sys,hashlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect
base=Path(__file__).resolve().parents[1]
root='/home/kong/fix_oran/hardware_migration_20261113'
manifest=json.loads((base/'audit_vendor_rf/ue_control_fixture/ue_control_preview/ue_control_patch_manifest.json').read_text())
script=r'''
from pathlib import Path
import subprocess,os,hashlib,json,shutil
root=Path(ROOT); expected=EXPECTED
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def no_rf():
 found=[]
 for p in Path('/proc').glob('[0-9]*'):
  try:
   exe=Path(os.readlink(p/'exe'))
   if exe.name in ['nr-uesoftmodem','nr-softmodem','lte-softmodem','lte-uesoftmodem']:found.append(str(p)+':'+str(exe))
  except OSError:pass
 assert not found,found
no_rf()
for name,want in expected.items():assert digest(root/name)==want['before_sha256'],name
driver=root/'driver-source/dpdkrf_v4/linux_drv/OAI_IF/libdpdkrf.so'
build=root/'ran/build-dpdkrf'; adapter=build/'liboai_dpdkrfdevif.so'; alias=build/'liboai_device.so'
assert alias.is_symlink() and alias.resolve()==adapter.resolve()
protected=[p for p in build.iterdir() if p.is_file() and (p.suffix=='.so' or p.name=='nr-uesoftmodem') and p.name not in ['liboai_dpdkrfdevif.so','liboai_device.so']]
protected.append(root/'ran/openair1/PHY/impl_defs_top.h')
before={str(p):digest(p) for p in protected}
backup=root/'backup/ue-control-binaries-before-reliable';backup.mkdir(exist_ok=False)
shutil.copy2(driver,backup/'libdpdkrf.so');shutil.copy2(adapter,backup/'liboai_dpdkrfdevif.so')
(backup/'alias.json').write_text(json.dumps({'path':str(alias),'target':os.readlink(alias)},indent=2))
result={'RF_started':False,'backup':str(backup),'binary_before':{str(driver):digest(driver),str(adapter):digest(adapter)},'protected_before':before,'build_logs':[]}
(backup/'manifest-before.json').write_text(json.dumps(result,indent=2))
p=subprocess.run(['python3',str(root/'scripts/patch_ue_control_reliable.py'),str(root),'--apply'],capture_output=True,text=True)
assert p.returncode==0,p.stderr
for name,want in expected.items():assert digest(root/name)==want['after_sha256'],name
env=os.environ.copy();env['PKG_CONFIG_PATH']=str(root/'deps-haswell/lib/pkgconfig')
jobs=[('driver',['make','-B','-C',str(driver.parent),'libdpdkrf.so']),('adapter',['cmake','--build',str(build),'--target','oai_dpdkrfdevif','-j2'])]
for label,cmd in jobs:
 no_rf()
 log=backup/(label+'-build.log')
 with log.open('w') as f:r=subprocess.run(['taskset','-c','6,8','nice','-n','10']+cmd,stdout=f,stderr=subprocess.STDOUT,env=env)
 result['build_logs'].append({'phase':label,'path':str(log),'exit':r.returncode})
 if r.returncode:
  result['failure']=label+' build failed';(backup/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result));raise SystemExit(r.returncode)
symbols=subprocess.check_output(['nm','-D','--defined-only',str(driver)],text=True)
assert ' dpdkrf_ue_control_barrier' in symbols
runtime_env=os.environ.copy();runtime_env['LD_LIBRARY_PATH']=':'.join(map(str,[build,root/'deps-haswell/lib',driver.parent,root/'deps/lib']))
ldd=subprocess.check_output(['ldd',str(adapter)],text=True,env=runtime_env)
assert 'not found' not in ldd,ldd
assert str(driver) in ldd,ldd
after={str(p):digest(p) for p in protected};assert before==after,'Protected hash changed'
assert alias.is_symlink() and alias.resolve()==adapter.resolve()
no_rf()
result.update({'source_sha':{name:digest(root/name) for name in expected},'header_sha':digest(root/'driver-source/dpdkrf_v4/linux_drv/vendor_rf_ue_control.h'),'binary_after':{str(driver):digest(driver),str(adapter):digest(adapter)},'protected_after':after,'protected_unchanged':before==after,'exported_symbol':[x for x in symbols.splitlines() if ' dpdkrf_ue_control_barrier' in x],'ldd':ldd,'alias':os.readlink(alias),'status':'deployed_built_RF_off'})
(backup/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
'''.replace('ROOT',repr(root)).replace('EXPECTED',repr(manifest))
c=connect('ue');s=c.open_sftp()
for name in ['patch_ue_control_reliable.py','vendor_rf_ue_control.h']:
 with s.open(root+'/scripts/'+name,'wb') as f:f.write((base/name).read_bytes())
s.close();payload=base64.b64encode(script.encode()).decode()
_,stdout,stderr=c.exec_command("sudo -n python3 -c 'import base64;exec(base64.b64decode(\""+payload+"\"))'",timeout=180)
out=stdout.read().decode(errors='replace');err=stderr.read().decode(errors='replace');code=stdout.channel.recv_exit_status();c.close()
record={'exit':code,'stderr':err}
try:record['result']=json.loads(out)
except Exception:record['stdout']=out
(base/'audit_vendor_rf/ue_control_deployment_result.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
print(json.dumps(record,indent=2));raise SystemExit(code)
