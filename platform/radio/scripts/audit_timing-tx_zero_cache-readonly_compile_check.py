"""Read-only gNB syntax check over stdin; no remote file, object, or RF action."""
from pathlib import Path
import base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import remote_ops

base=Path(__file__).resolve().parent
source=(base/'prototype-dpdkrf_lib.c').read_text(encoding='utf-8')
header=(base/'vendor_rf_tx_zero_cache.h').read_text(encoding='utf-8')
source=source.replace('#include "vendor_rf_tx_zero_cache.h"',
                      '#line 1 "stdin_vendor_rf_tx_zero_cache.h"\n'+header+
                      '\n#line 14 "stdin_prototype_dpdkrf_lib.c"')
payload=base64.b64encode(source.encode()).decode()
script=r'''
import base64,hashlib,json,os,shlex,subprocess,time
from pathlib import Path
root=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
driver=root/'driver-source'
assert hashlib.sha256((driver/'dpdkrf_lib.c').read_bytes()).hexdigest()=='d862b3ae6cf8da953bee7a8b6a80d563bae4a167778e87595935a35355be54f2'
os.sched_setaffinity(0,{0});os.nice(19)
env=os.environ.copy();env['PKG_CONFIG_PATH']=str(root/'deps-haswell/lib/pkgconfig')
pc=['pkg-config','--define-prefix']
version=subprocess.check_output(pc+['--modversion','libdpdk'],env=env,text=True).strip()
assert version=='20.11.10',version
cflags=shlex.split(subprocess.check_output(pc+['--cflags','libdpdk'],env=env,text=True))
argv=['gcc','-O2']+cflags+['-DALLOW_EXPERIMENTAL_API','-pthread','-fPIC','-march=haswell',
     '-I'+str(driver),'-I'+str(driver/'OAI_IF'),'-c','-o','/dev/null','-x','c','-']
source=base64.b64decode(PAYLOAD)
before={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in
        [driver/'dpdkrf_lib.c',driver/'OAI_IF/libdpdkrf.so',driver/'OAI_IF/Makefile']}
start=time.monotonic()
r=subprocess.run(argv,input=source,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,timeout=25)
after={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in before}
assert before==after
print(json.dumps({'scope':'full TU compile stdin to /dev/null; no persistent outputs or RF','version':version,
 'argv':argv,'exit':r.returncode,'stdout':r.stdout.decode(errors='replace'),
 'stderr':r.stderr.decode(errors='replace'),'elapsed_s':time.monotonic()-start,
 'protected_unchanged':before==after,'protected_hashes':after,
 'source_stdin_sha256':hashlib.sha256(source).hexdigest(),'nice':os.getpriority(os.PRIO_PROCESS,0),
 'affinity':sorted(os.sched_getaffinity(0))}))
'''.replace('PAYLOAD',repr(payload))
c=remote_ops.connect('gnb')
try:
 _,out,err=c.exec_command('python3 -',timeout=35)
 out.channel.sendall(script.encode());out.channel.shutdown_write()
 output=out.read().decode();errors=err.read().decode();code=out.channel.recv_exit_status()
 result={'remote_exit':code,'stderr':errors}
 try:result['result']=json.loads(output)
 except json.JSONDecodeError:result['stdout']=output
 (base/'full-driver-stdin-compile-result.json').write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps(result,indent=2))
finally:c.close()
