"""Compile reviewed existing-API wrapper only. Never starts EAL or controls."""
import argparse,base64,json,shlex,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from remote_ops import run
SCRIPT=r'''
from pathlib import Path
import base64,hashlib,json,os,re,shlex,subprocess
R=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113');D=R/'driver-source';B=R/'ran/build-dpdkrf';stage=R/'private/gnb-full-state-get-v1'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def no_rf():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   if (p/'comm').read_text().strip() in ('nr-softmodem','nr-uesoftmodem'):raise RuntimeError('radio active')
  except (FileNotFoundError,PermissionError,ProcessLookupError):pass
no_rf()
protected=[D/'OAI_IF/libdpdkrf.so',D/'drv_if.c',B/'nr-softmodem',B/'liboai_dpdkrfdevif.so']
before={str(p):sha(p) for p in protected}
assert before[str(protected[0])]=='997d6be5b3f6f84a9e776cdc97520996ba032d2471be9ff05aec643184c31bd8'
assert before[str(protected[1])]=='c4aae54da25082e48700f8c50e341f8e09fd84db968e50ba49a70a1864f00540'
symbols=subprocess.check_output(['nm','-D','--defined-only',str(protected[0])],text=True)
for s in ['onCmdSetHw','dpdk_control_message_size','ctrl_getBoardInfo']:assert re.search(r'\b'+s+r'$',symbols,re.M),s
stage.mkdir(mode=0o700,exist_ok=False)
src=stage/'gnb_full_state_get.c';src.write_bytes(base64.b64decode(SOURCE))
header=stage/'gnb_control_state_abi.h';header.write_bytes(base64.b64decode(HEADER_DATA))
env=dict(os.environ,PKG_CONFIG_PATH=str(R/'deps-haswell/lib/pkgconfig'),LD_LIBRARY_PATH=str(R/'deps-haswell/lib')+':'+str(D/'OAI_IF')+':'+str(R/'deps/lib'))
flags=shlex.split(subprocess.check_output(['pkg-config','--cflags','--libs','libdpdk'],env=env,text=True))
exe=stage/'gnb_full_state_get'
cmd=['taskset','-c','2','nice','-n','10','cc','-std=gnu11','-O2','-fPIC','-march=haswell','-Werror=implicit-function-declaration',str(src),'-o',str(exe),'-L'+str(D/'OAI_IF'),'-Wl,-rpath,'+env['LD_LIBRARY_PATH'],'-ldpdkrf']+flags+['-lm','-pthread','-ldl']
p=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=45);(stage/'build.log').write_text(p.stdout+p.stderr)
assert p.returncode==0,(p.returncode,(p.stdout+p.stderr)[-4000:])
p=subprocess.run(['taskset','-c','2','nice','-n','10',str(exe),'--self-test'],env=env,capture_output=True,text=True,timeout=10)
assert p.returncode==0 and '"EAL_started":false' in p.stdout,(p.returncode,p.stderr)
ldd=subprocess.check_output(['ldd',str(exe)],env=env,text=True);assert 'not found' not in ldd and str(protected[0]) in ldd
deps={}
for line in ldd.splitlines():
 m=re.search(r'=> (/[^ ]+)',line)
 if m:
  q=Path(m[1]);deps[str(q)]=sha(q)
  if q.name.startswith('librte_'):assert str(R/'deps-haswell/lib')+'/' in str(q)
after={str(p):sha(p) for p in protected};assert before==after
no_rf()
out={'stage':str(stage),'executable':str(exe),'executable_sha256':sha(exe),'source_sha256':sha(src),'header_sha256':sha(header),'build_command':cmd,'plan_selftest':p.stdout.strip(),'deps':deps,'protected_unchanged':True,'protected_sha256':after,'EAL_started':False,'RF_control_sent':False}
(stage/'build-manifest.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(out))
'''
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args()
 if not a.execute:print(json.dumps({'plan':'scratch compile plus --self-test only; no hardware control'}));raise SystemExit()
 source=(Path(__file__).parent/'gnb_full_state_get.c').read_bytes()
 header=(Path(__file__).parent/'gnb_control_state_abi.h').read_bytes()
 script=SCRIPT.replace('SOURCE',repr(base64.b64encode(source).decode())).replace('HEADER_DATA',repr(base64.b64encode(header).decode()))
 r=run('gnb','sudo -n python3 -c '+shlex.quote(script),90)
 if r.get('exit')!=0:print(r);raise SystemExit(1)
 d=json.loads(r['stdout']);(Path(__file__).parent/'gnb-full-state-build.json').write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({k:d[k] for k in ('stage','executable_sha256','plan_selftest','protected_unchanged','EAL_started','RF_control_sent')}))
