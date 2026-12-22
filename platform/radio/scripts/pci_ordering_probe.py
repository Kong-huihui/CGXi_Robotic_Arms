"""Bounded comparison of data-NIC PCIe ordering; restore config in finally."""
from pathlib import Path
import subprocess,os,json
r=Path(__file__).resolve().parents[1]
assert os.geteuid()==0
for p in Path('/proc').glob('[0-9]*'):
 try:
  if (p/'exe').resolve().name in ('nr-softmodem','nr-uesoftmodem','build-driver-probe'):
   raise RuntimeError('Stop active radio/probe first')
 except (FileNotFoundError,PermissionError): pass
devices=['0000:05:00.0','0000:05:00.1']
before={}
def cfg(dev,value=None):
 return subprocess.check_output(['setpci','-s',dev,'CAP_EXP+8.w'+('='+value if value else '')],text=True).strip()
for dev in devices:
 assert (Path('/sys/bus/pci/devices')/dev/'vendor').read_text().strip()=='0x15b3'
 before[dev]=cfg(dev)
record={'before':before,'mask':'0810','purpose':'Disable only Relaxed Ordering and No Snoop for one bounded comparison'}
try:
 for dev in devices: cfg(dev,'0000:0810')
 record['during']={d:cfg(d) for d in devices}
 env=os.environ.copy()
 env['LD_LIBRARY_PATH']=str(r/'driver-source/OAI_IF')+':'+str(r/'deps/lib')
 env['DPDKRF_PACKET_DIAGNOSTICS']='1'
 command=[str(r/'build-driver-probe'),'-l','2,4,6','--main-lcore','2','--iova-mode=va','-a','0000:05:00.0','--file-prefix','probe-ctrl','--socket-mem','2048']
 with (r/'private/ordering28.log').open('w') as log:
  result=subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=30)
 record['exit']=result.returncode
finally:
 for dev,value in before.items(): cfg(dev,value+':0810')
 record['after']={d:cfg(d) for d in devices}
 (r/'evidence/pci-ordering28.json').write_text(json.dumps(record,indent=2)+'\n')
 print(json.dumps(record),flush=True)
