"""RF-off IRQ policy and brief idle counters. No hardware/policy writes."""
from pathlib import Path
import json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect

SCRIPT=r'''
import glob,json,os,time,subprocess,shutil
from pathlib import Path
def read(p):
 try:return Path(p).read_text().strip()
 except OSError:return None
active=[]
for p in Path('/proc').glob('[0-9]*'):
 try:
  if (p/'comm').read_text().strip()=='nr-softmodem':active.append(int(p.name))
 except OSError:pass
if active:
 print(json.dumps({'status':'skipped_RF_active','pids':active}));raise SystemExit(0)
def snapshot():return {'unix':time.time(),'interrupts':read('/proc/interrupts'),'softirqs':read('/proc/softirqs'),'stat':read('/proc/stat')}
a=snapshot();time.sleep(2);b=snapshot()
irqs=[]
for line in (b['interrupts'] or '').splitlines():
 if ':' not in line:continue
 label,rest=line.split(':',1)
 if not label.strip().isdigit():continue
 irq=label.strip();cols=rest.split();name=' '.join(cols[32:])
 mask=read('/proc/irq/'+irq+'/smp_affinity_list');eff=read('/proc/irq/'+irq+'/effective_affinity_list')
 irqs.append({'irq':int(irq),'name':name,'affinity':mask,'effective':eff,'cpu4_total':int(cols[4])})
paths=['/sys/devices/system/cpu/intel_pstate/status','/sys/devices/system/cpu/intel_pstate/no_turbo','/sys/devices/system/cpu/intel_pstate/max_perf_pct','/sys/devices/system/cpu/intel_pstate/min_perf_pct']
paths+=glob.glob('/sys/devices/system/cpu/cpu[045]/cpufreq/*')
paths+=glob.glob('/sys/devices/system/cpu/cpu[045]/thermal_throttle/*')
paths+=glob.glob('/sys/class/thermal/thermal_zone*/temp')+glob.glob('/sys/class/thermal/thermal_zone*/type')
paths+=glob.glob('/sys/class/powercap/intel-rapl:0/constraint_*')
turbostat=None
exe=shutil.which('turbostat')
if exe:
 try:
  q=subprocess.run([exe,'--quiet','--interval','1','--num_iterations','1','--cpu','4','--show','CPU,Busy%,Bzy_MHz,Avg_MHz,IRQ,SMI,CoreTmp,PkgTmp,PkgWatt'],capture_output=True,text=True,timeout=8)
  turbostat={'exit':q.returncode,'stdout':q.stdout,'stderr':q.stderr}
 except Exception as e:turbostat={'error':str(e)}
print(json.dumps({'status':'RF_off_idle_readonly','before':a,'after':b,'irq_affinity':irqs,'sysfs':{p:read(p) for p in paths if Path(p).is_file()},'turbostat':turbostat,'limits':'RF off 2-second idle counters do not identify loaded pauses; sysfs frequency is not APERF actual busy clock.'}))
'''

if __name__=='__main__':
    c=connect('gnb')
    try:
        i,o,e=c.exec_command('sudo -n nice -n 19 taskset -c 0 python3 -',timeout=20)
        i.write(SCRIPT);i.flush();i.channel.shutdown_write()
        out=o.read().decode();err=e.read().decode();code=o.channel.recv_exit_status()
        result={'exit':code,'stderr':err,'collected_unix':time.time(),'result':json.loads(out)}
        p=Path(__file__).with_name('after-fixed155-irq-thermal.json')
        p.write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps({'path':str(p),'exit':code,'status':result['result']['status'],'turbostat':result['result'].get('turbostat')}))
    finally:c.close()
