"""Compile/run pure fake-hardware tests on idle supplier; never starts RF."""
from pathlib import Path
import json,shlex,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect
base=Path(__file__).resolve().parents[1]
preview=base/'audit_vendor_rf/ue_control_fixture/ue_control_preview'
source=preview/'driver-source/dpdkrf_v4/linux_drv'
directory='/tmp/oran-ue-control-selftest-'+str(time.time_ns())
c=connect('vendor_gnb');s=c.open_sftp();s.mkdir(directory);s.mkdir(directory+'/OAI_IF')
files={'drv_if.c':source/'drv_if.c','vendor_rf_ue_control.h':base/'vendor_rf_ue_control.h','dpdkrf_lib.h':base/'audit_vendor_rf/ue_control_current_input/driver-source__dpdkrf_v4__linux_drv__dpdkrf_lib.h','test.c':base/'audit_vendor_rf/test_ue_control_reliable.c'}
for name,path in files.items():
 with s.open(directory+'/'+name,'wb') as f:f.write(path.read_bytes())
with s.open(directory+'/OAI_IF/udp_server.h','wb') as f:f.write(b'/* PYTHON_GUI disabled in isolated test. */\n')
control=(source/'drv_if.c').read_text(encoding='utf-8').split('#define USE_SEMP')[0]
with s.open(directory+'/control_shared.c','wb') as f:f.write(control.encode())
loader=r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <assert.h>
#include <stdio.h>
int main(void){void*h=dlopen("./libcontrol_test.so",RTLD_LAZY|RTLD_NODELETE|RTLD_GLOBAL);if(!h){puts(dlerror());return 1;}assert(dlsym(RTLD_DEFAULT,"dpdkrf_ue_control_barrier"));puts("DLSYM_CONTROL_BARRIER_PASS");return 0;}
'''
with s.open(directory+'/loader_test.c','wb') as f:f.write(loader.encode())
s.close();out={'directory':directory,'host':'idle vendor_gnb','RF_started':False}
cmd='cd '+shlex.quote(directory)+' && taskset -c 2 nice -n 10 gcc -O1 -g -std=gnu11 -fsanitize=address,undefined -fno-omit-frame-pointer -ffunction-sections -fdata-sections -Wl,--gc-sections test.c -lpthread -lm -o test && ASAN_OPTIONS=detect_leaks=0:abort_on_error=1 taskset -c 2 nice -n 10 ./test > test.stdout 2> test.stderr && taskset -c 2 nice -n 10 gcc -O1 -shared -fPIC control_shared.c -lpthread -o libcontrol_test.so && gcc loader_test.c -ldl -o loader_test && ./loader_test > loader.stdout'
_,stdout,stderr=c.exec_command(cmd,timeout=45);out['compiler_stdout']=stdout.read().decode(errors='replace');out['compiler_stderr']=stderr.read().decode(errors='replace');out['exit']=stdout.channel.recv_exit_status()
s=c.open_sftp()
for name in ['test.stdout','test.stderr','loader.stdout']:
 try:out[name]=s.open(directory+'/'+name).read().decode(errors='replace')
 except IOError:pass
s.close();c.close()
(base/'audit_vendor_rf/ue_control_selftest_result.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in out.items() if k not in ['test.stdout','test.stderr']},indent=2))
print(out.get('test.stdout','')[-2000:]);print(out.get('test.stderr','')[-4000:])
raise SystemExit(out['exit'])
