"""One RF-off, isolated v2 build/copy/registration operation. Default is plan-only.

Writes only new reference-current-io/ue-current-v2-reliable[-source-input]
directories; never installs launchers, modifies PHY/lower, or starts RF. Parent
must explicitly provide the maintenance window before invoking --execute.
"""
from pathlib import Path
import argparse,base64,hashlib,json,re,sys,datetime,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect
from reference_reliable_v2 import ABI,REF,LOWER,LOWER_SHA,ADAPTER_SOURCE_SHA,NAME

HERE=Path(__file__).resolve().parent;LOCAL=HERE.parent
G='/home/yuzhuo/fix_oran/hardware_migration_20261113'
U='/home/kong/fix_oran/hardware_migration_20261113'

def remote(role,code,timeout=60):
 # Send program through stdin: adapter payload may exceed Linux's per-argument
 # limit, and shell interpolation must never touch binary/base64 contents.
 c=connect(role)
 try:
  stdin,stdout,stderr=c.exec_command('sudo -n python3 -',timeout=timeout)
  stdin.write(code);stdin.flush();stdin.channel.shutdown_write()
  output=stdout.read().decode();error=stderr.read().decode();rc=stdout.channel.recv_exit_status()
 finally:c.close()
 log=LOCAL/'private_snapshots/reference-v2-maintenance';log.mkdir(exist_ok=True)
 (log/(str(time.time_ns())+'-'+role+'.json')).write_text(json.dumps({'exit':rc,'stderr':error,'stdout':output},indent=2),encoding='utf-8')
 if rc!=0:raise RuntimeError(role+' isolated operation failed; private reference-v2-maintenance log retains stderr')
 return json.loads(output)

CHECK_RF="""import subprocess
for comm in ('nr-softmodem','nr-uesoftmodem'):
 assert subprocess.run(['pgrep','-x',comm],stdout=subprocess.DEVNULL).returncode==1,'RF must be stopped'
"""

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true')
 p.add_argument('--resume-gnu-compile',action='store_true',help='Only resume the recorded first compile failure into a fresh gnu-build subdirectory')
 a=p.parse_args();assert not a.resume_gnu_compile or a.execute
 source=HERE/'reference_ue_v2_reliable_proposal/source'
 payload={x.name:x.read_bytes() for x in source.iterdir() if x.is_file()}
 assert hashlib.sha256(payload['dpdkrf_oai.c']).hexdigest()==ADAPTER_SOURCE_SHA
 assert set(payload)=={'dpdkrf_oai.c','dpdkrf_oai.h','dpdkrf_if.h','dpdkrf_timestamp.h'}
 source_hashes={k:hashlib.sha256(v).hexdigest()for k,v in payload.items()}
 baseline=json.loads((LOCAL/'private_snapshots/recent/long144/ue/manifest.json').read_text(encoding='utf-8'))
 deps={str(Path(path).as_posix())[len(U)+1:]:value for path,value in baseline['mapped_libraries'].items()
       if path.startswith(U+'/deps-haswell/lib/') and Path(path).name.startswith('librte_')}
 assert len(deps)>100 and any(Path(x).name.startswith('librte_eal.')for x in deps)
 plan={'status':'plan_only','gnb_source':G+'/reference-current-io/'+NAME+'-source-input',
       'gnb_output':G+'/reference-current-io/'+NAME,'ue_output':U+'/reference-current-io/'+NAME,
       'source_hashes':source_hashes,'reference_hashes':REF,'lower_sha256':LOWER_SHA,
       'registered_dpdk_files':len(deps),'RF_started':False,'existing_files_modified':False}
 if not a.execute:print(json.dumps(plan,indent=2));return
 delivery=HERE/'reference_v2_delivery'
 if a.resume_gnu_compile:assert delivery.is_dir() and (delivery/'ue-before.json').is_file()
 else:delivery.mkdir(exist_ok=False)
 def save(name,value):(delivery/name).write_text(json.dumps(value,indent=2)+'\n',encoding='utf-8')
 before_code=CHECK_RF+'''
from pathlib import Path
import hashlib,json
root=Path(ROOT)
ref=REFS;deps=DEPS
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
for name,h in ref.items():assert sha(root/'reference-ue-bin'/name)==h,('Reference changed',name)
assert sha(root/LOWER_PATH)==LOWER_HASH,'Reliable lower changed'
originals={str(p.relative_to(root)):sha(p)for p in (root/'ran/build-dpdkrf').iterdir() if p.is_file() and (p.name=='nr-uesoftmodem' or p.suffix=='.so')}
originals.update({str(Path('reference-ue-bin')/k):v for k,v in ref.items()});originals[LOWER_PATH]=LOWER_HASH
dependency={}
for rel,h in deps.items():
 p=root/rel;assert p.resolve()==p and sha(p)==h,('DPDK changed',rel)
 s=p.stat();dependency[rel]={'sha256':h,'identity':[s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns]}
assert not (root/'reference-current-io'/NAME).exists(),'Fresh v2 destination required'
print(json.dumps({'originals':originals,'dependencies':dependency}))
'''.replace('ROOT',repr(U)).replace('REFS',repr(REF)).replace('DEPS',repr(deps)).replace('LOWER_PATH',repr(LOWER)).replace('LOWER_HASH',repr(LOWER_SHA)).replace('NAME',repr(NAME))
 before=remote('ue',before_code,60)
 if a.resume_gnu_compile:
  assert before==json.loads((delivery/'ue-before.json').read_text(encoding='utf-8')),'Protected UE state changed since initial attempt'
  save('ue-before-gnu-retry.json',before)
 else:save('ue-before.json',before)
 staged={k:base64.b64encode(v).decode()for k,v in payload.items()}
 staged['build_reference_current_io.py']=base64.b64encode((LOCAL/'build_reference_current_io.py').read_bytes()).decode()
 stage_code=CHECK_RF+'''
from pathlib import Path
import json,base64,hashlib
root=Path(ROOT);base=root/'reference-current-io';src=base/(NAME+'-source-input');out=base/NAME
assert not src.exists() and not out.exists(),'Fresh v2 build paths required'
src.mkdir()
for name,value in FILES.items():
 assert '/'not in name
 (src/name).write_bytes(base64.b64decode(value))
print(json.dumps({'source':str(src),'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest()for p in src.iterdir()}}))
'''.replace('ROOT',repr(G)).replace('NAME',repr(NAME)).replace('FILES',repr(staged))
 if a.resume_gnu_compile:
  helper=(LOCAL/'build_reference_current_io.py').read_text(encoding='utf-8')
  anchor="c+=['-march=haswell','-mno-avx512f','-g']";assert helper.count(anchor)==1
  helper=helper.replace(anchor,"c+=['-march=haswell','-mno-avx512f','-g','-D_GNU_SOURCE']")
  retry_code=CHECK_RF+'''
from pathlib import Path
import hashlib,json,base64
r=Path(ROOT)/'reference-current-io';src=r/(NAME+'-source-input');out=r/NAME
old=json.loads((out/'result.json').read_text())
assert old['status']=='plan_only' and old['protected_reference_hashes_unchanged'] and old['source_inputs_unchanged']
assert 'RTLD_DEFAULT' in (out/'compile.stderr').read_text() and not (out/'loader/liboai_dpdkrfdevif.so').exists()
for name,h in EXPECTED.items():assert hashlib.sha256((src/name).read_bytes()).hexdigest()==h
new=src/'build_reference_current_io_gnu.py';assert not new.exists() and not (out/'gnu-build').exists()
new.write_bytes(base64.b64decode(HELPER))
print(json.dumps({'new_helper':str(new),'new_compile_flag':'-D_GNU_SOURCE','failure_logs_preserved':True}))
'''.replace('ROOT',repr(G)).replace('NAME',repr(NAME)).replace('EXPECTED',repr(source_hashes)).replace('HELPER',repr(base64.b64encode(helper.encode()).decode()))
  save('gnb-gnu-retry-staging.json',remote('gnb',retry_code))
 else:save('gnb-staging.json',remote('gnb',stage_code))
 build_code=CHECK_RF+'''
from pathlib import Path
import json,subprocess,base64,hashlib
r=Path(ROOT);src=r/'reference-current-io'/(NAME+'-source-input');out=r/'reference-current-io'/NAME
if GNU_RETRY:out=out/'gnu-build'
helper='build_reference_current_io_gnu.py'if GNU_RETRY else'build_reference_current_io.py'
cmd=['taskset','-c','2','nice','-n','10','python3',str(src/helper),'ue','--current-source-dir',str(src),'--output',str(out),'--execute']
p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=180)
label='build-wrapper-gnu'if GNU_RETRY else'build-wrapper'
(src/(label+'.stdout')).write_text(p.stdout);(src/(label+'.stderr')).write_text(p.stderr)
assert p.returncode==0,'Isolated build failed; wrapper logs retained'
result=json.loads((out/'result.json').read_text())
assert result['status']=='built_not_deployed' and result['protected_reference_hashes_unchanged'] and result['source_inputs_unchanged']
assert result['abi_values']==ABI_VALUE
lib=out/'loader/liboai_dpdkrfdevif.so'
assert b'dpdkrf_ue_control_barrier' in lib.read_bytes() and b'UE hardware control state not verified' in lib.read_bytes()
print(json.dumps({'result':result,'adapter':base64.b64encode(lib.read_bytes()).decode()}))
'''.replace('ROOT',repr(G)).replace('NAME',repr(NAME)).replace('ABI_VALUE',repr(ABI)).replace('GNU_RETRY',repr(a.resume_gnu_compile))
 built=remote('gnb',build_code,240);save('gnb-build-result.json',built['result'])
 adapter=base64.b64decode(built['adapter']);adapter_sha=hashlib.sha256(adapter).hexdigest()
 assert adapter_sha==built['result']['output_sha256']
 registry={'version':1,'role':'ue','name':NAME,'abi':ABI,'source_hashes':source_hashes,
  'reference_hashes':REF,'lower_sha256':LOWER_SHA,'adapter_sha256':adapter_sha,
  'protected_reference_unchanged':True,'dpdk_dependencies':before['dependencies']}
 registry_bytes=(json.dumps(registry,indent=2)+'\n').encode();registry_sha=hashlib.sha256(registry_bytes).hexdigest()
 guard=(HERE/'reference_reliable_v2.py').read_text(encoding='utf-8')
 assert guard.count("REGISTRATION_SHA256 = 'UNBUILT'")==1
 guard=guard.replace("REGISTRATION_SHA256 = 'UNBUILT'","REGISTRATION_SHA256 = '"+registry_sha+"'")
 (delivery/'reference_reliable_v2.py').write_text(guard,encoding='utf-8')
 (delivery/'registration.json').write_bytes(registry_bytes)
 (delivery/'liboai_dpdkrfdevif.so').write_bytes(adapter)
 target_files={'loader/liboai_dpdkrfdevif.so':adapter,'registration.json':registry_bytes,
               'reference_reliable_v2.py':guard.encode(),'build-result.json':json.dumps(built['result'],indent=2).encode()}
 copy_code=CHECK_RF+'''
from pathlib import Path
import hashlib,json,base64,importlib.util
root=Path(ROOT);target=root/'reference-current-io'/NAME
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
for rel,h in ORIGINALS.items():assert sha(root/rel)==h,('Protected UE artifact changed during build',rel)
assert not target.exists(),'Do not overwrite an earlier v2 candidate'
target.mkdir();(target/'loader').mkdir()
for rel,encoded in FILES.items():(target/rel).write_bytes(base64.b64decode(encoded))
(target/'loader/liboai_device.so').symlink_to('liboai_dpdkrfdevif.so')
spec=importlib.util.spec_from_file_location('sealed_reference_v2',target/'reference_reliable_v2.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
verified=module.verify_package(root,full_hash=True)
for rel,h in ORIGINALS.items():assert sha(root/rel)==h,('Protected UE artifact changed after copy',rel)
print(json.dumps({'status':'v2_ready_no_launcher_deployed','loader':verified['loader'],'adapter_sha256':verified['adapter_sha256'],'registration_sha256':verified['registration_sha256'],'protected_unchanged':True,'RF_started':False}))
'''.replace('ROOT',repr(U)).replace('NAME',repr(NAME)).replace('ORIGINALS',repr(before['originals'])).replace('FILES',repr({k:base64.b64encode(v).decode()for k,v in target_files.items()}))
 result=remote('ue',copy_code,120);save('deployment-result.json',result)
 print(json.dumps(result,indent=2))

if __name__=='__main__':main()
