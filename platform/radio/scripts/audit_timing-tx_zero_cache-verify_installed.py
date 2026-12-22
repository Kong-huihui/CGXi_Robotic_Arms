"""Read-only final installed-file and standalone lower-loader verification."""
from pathlib import Path
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect
BASE=Path(__file__).resolve().parent
state=json.loads((BASE/'deployed-manifest.json').read_text(encoding='utf-8'))
script=r'''
import hashlib,json,os,subprocess
from pathlib import Path
s=STATE
root=Path(s['root']);source=root/'driver-source/dpdkrf_lib.c';header=root/'driver-source/vendor_rf_tx_zero_cache.h';lib=root/'driver-source/OAI_IF/libdpdkrf.so'
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
assert sha(source)==s['after_source'] and sha(header)==s['new_header_sha256'] and sha(lib)==s['candidate_lib_sha256']
assert all(sha(p)==h for p,h in s['protected_before'].items())
active=[]
for p in Path('/proc').glob('[0-9]*'):
 try:
  exe=(p/'exe').resolve()
  if exe.name=='nr-softmodem' and exe.is_relative_to(root):active.append(int(p.name))
 except (FileNotFoundError,PermissionError):pass
assert not active,active
env=os.environ.copy();env['LD_LIBRARY_PATH']=':'.join(str(p) for p in [root/'deps-haswell/lib',lib.parent,root/'deps/lib'])
q=subprocess.run(['ldd','-r',str(lib)],capture_output=True,text=True,env=env,timeout=15)
assert q.returncode==0 and 'undefined symbol' not in q.stdout+q.stderr and 'not found' not in q.stdout+q.stderr
alias=root/'ran/build-dpdkrf/liboai_device.so'
assert alias.resolve()==root/'ran/build-dpdkrf/liboai_dpdkrfdevif.so'
print(json.dumps({'status':'RF_off_installed_default_off_verified','RF_started':False,'active_owned_gnb':active,'lower_sha256':sha(lib),'source_sha256':sha(source),'header_sha256':sha(header),'protected_unchanged':True,'lower_ldd_r':q.stdout,'stderr':q.stderr,'mode':oct(lib.stat().st_mode&0o777),'uid':lib.stat().st_uid,'gid':lib.stat().st_gid,'device_alias':str(alias.resolve()),'default':'Driver only; global cache flag initialized0 and no launcher/env files changed.'}))
'''.replace('STATE',repr(state))
c=connect('gnb')
try:
 i,o,e=c.exec_command('sudo -n nice -n 19 taskset -c 0 python3 -',timeout=25)
 i.write(script);i.flush();i.channel.shutdown_write()
 output=o.read().decode();err=e.read().decode();code=o.channel.recv_exit_status()
 result={'exit':code,'stderr':err,'result':json.loads(output) if output else None}
 (BASE/'deployed-final-verification.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
 assert code==0,result
 print(json.dumps({k:v for k,v in result['result'].items() if k!='lower_ldd_r'},indent=2))
finally:c.close()
