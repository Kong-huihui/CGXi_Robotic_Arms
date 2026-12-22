"""Authorized scratch-only compile/selftest. Never initializes EAL or RF."""
import argparse,base64,hashlib,json,shlex,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from remote_ops import run
from rf_channel_plan import NAMES,values

def assets():
    h='/* Generated fixed plan table; no arbitrary-frequency input. */\nstruct iq_fixed_plan { const char *name; int64_t hz; unsigned mhz,prbs; };\n'
    h+='#define IQ_PLAN_HELPER_SHA "'+hashlib.sha256((ROOT/'rf_channel_plan.py').read_bytes()).hexdigest()+'"\n'
    h+='static const struct iq_fixed_plan iq_fixed_plans[]={\n'
    for n in NAMES:
        v=values(n);h+='  {"%s",INT64_C(%d),%d,%d},\n'%(n,v['nominal_hz'],v['bandwidth_hz']//1000000,v['prbs'])
    h+='};\n'
    return {'ue_iq_capture_current.c':(Path(__file__).parent/'ue_iq_capture_current.c').read_bytes(),'iq_probe_plan.h':h.encode()}

SCRIPT=r'''
from pathlib import Path
import base64,hashlib,json,os,re,shlex,shutil,subprocess,time
R=Path('/home/kong/fix_oran/hardware_migration_20261113');D=R/'driver-source/dpdkrf_v4/linux_drv';B=R/'ran/build-dpdkrf'
stage=R/'private/iq-capture-current-v1'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def no_radio():
 for p in Path('/proc').glob('[0-9]*'):
  try:
   if (p/'comm').read_text().strip() in ('nr-softmodem','nr-uesoftmodem'):raise RuntimeError('radio process active')
  except (FileNotFoundError,PermissionError,ProcessLookupError):pass
no_radio()
protected=[D/'OAI_IF/libdpdkrf.so',B/'nr-uesoftmodem',B/'liboai_dpdkrfdevif.so',D/'vendor_rf_ue_rx_generation.h',D/'dpdkrf_lib.h',D/'OAI_IF/dpdkrf_if.h']
before={str(p):sha(p) for p in protected}
assert before[str(protected[0])]=='60ecf2e1cefe87bc0af03d35c4c4ea386c5c6688798742f0dcabc895a11f2d60'
assert before[str(D/'vendor_rf_ue_rx_generation.h')]=='e70fcef5777c2fd5b1f20a1e7a87c82131d7d632e7d34b4cabe0ad77c767697c'
stage.mkdir(mode=0o700,exist_ok=False)
for name,data in ASSETS.items():(stage/name).write_bytes(base64.b64decode(data))
inc=stage/'include';(inc/'OAI_IF').mkdir(parents=True)
for rel in ['vendor_rf_ue_rx_generation.h','dpdkrf_lib.h','OAI_IF/dpdkrf_if.h']:shutil.copy2(D/rel,inc/rel)
env=dict(os.environ,PKG_CONFIG_PATH=str(R/'deps-haswell/lib/pkgconfig'),LD_LIBRARY_PATH=str(R/'deps-haswell/lib')+':'+str(D/'OAI_IF')+':'+str(R/'deps/lib'))
flags=shlex.split(subprocess.check_output(['pkg-config','--cflags','--libs','libdpdk'],env=env,text=True))
exe=stage/'ue_iq_capture_current'
cmd=['taskset','-c','6,8','nice','-n','10','cc','-std=gnu11','-O2','-fPIC','-march=haswell','-Werror=implicit-function-declaration','-I'+str(inc),str(stage/'ue_iq_capture_current.c'),'-o',str(exe),'-L'+str(D/'OAI_IF'),'-Wl,-rpath,'+env['LD_LIBRARY_PATH'],'-ldpdkrf']+flags+['-lm','-pthread']
p=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=45)
(stage/'build.log').write_text(p.stdout+p.stderr)
if p.returncode:print(json.dumps({'stage':str(stage),'build_exit':p.returncode,'build_tail':(p.stdout+p.stderr)[-5000:]}));raise SystemExit(1)
no_radio()
selftest=subprocess.run(['taskset','-c','6,8','nice','-n','10',str(exe),'--self-test'],env=env,capture_output=True,text=True,timeout=15)
assert selftest.returncode==0,(selftest.returncode,selftest.stderr)
ldd=subprocess.check_output(['ldd',str(exe)],env=env,text=True)
assert 'not found' not in ldd and str(D/'OAI_IF/libdpdkrf.so') in ldd
deps={}
for line in ldd.splitlines():
 m=re.search(r'=> (/[^ ]+)',line)
 if m:
  q=Path(m.group(1));deps[str(q)]=sha(q)
  if q.name.startswith('librte_'):assert str(R/'deps-haswell/lib')+'/' in str(q),str(q)
relocs=subprocess.check_output(['readelf','-r',str(exe)],text=True)
assert not any('COPY' in l and any(n in l for n in ['ue_rxgen','gDpdkBuf']) for l in relocs.splitlines()),'copy relocation of shared ring/tag globals'
after={str(p):sha(p) for p in protected};assert before==after,'protected changes'
no_radio()
result={'stage':str(stage),'executable':str(exe),'executable_sha256':sha(exe),'build_command':cmd,'selftest':selftest.stdout.strip(),'deps':deps,'protected_unchanged':True,'protected_sha256':after,'sources':{str(p.relative_to(stage)):sha(p) for p in stage.rglob('*') if p.is_file() and p.suffix in ('.c','.h')},'EAL_started':False,'RF_started':False,'control_sent':False,'time_unix':time.time()}
(stage/'build-manifest.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
'''
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args()
    payload=SCRIPT.replace('ASSETS',repr({k:base64.b64encode(v).decode() for k,v in assets().items()}))
    if not a.execute:print(json.dumps({'mode':'plan','scratch':'/home/kong/fix_oran/hardware_migration_20261113/private/iq-capture-current-v1','files':{k:hashlib.sha256(v).hexdigest() for k,v in assets().items()},'no_EAL_RF_or_controls':True}));raise SystemExit()
    r=run('ue','sudo -n python3 -c '+shlex.quote(payload),90)
    out=Path(__file__).parent/'iq-capture-scratch-build.json'
    if r.get('exit')!=0:
        out.write_text(json.dumps(r,indent=2),encoding='utf-8');print(r);raise SystemExit(1)
    d=json.loads(r['stdout']);out.write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:d[k] for k in ('stage','executable','executable_sha256','selftest','protected_unchanged','EAL_started','RF_started','control_sent')}))
