"""Read own gNB queue source/capabilities; no EAL or RF process is started."""
from pathlib import Path
import json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect

SCRIPT=r'''
import json,glob,os,subprocess,shutil,time
from pathlib import Path
base=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
def read(p):
 try:return Path(p).read_text().strip()
 except OSError:return None
paths=['/proc/cmdline','/sys/bus/pci/devices/0000:05:00.0/numa_node','/sys/devices/system/node/online','/sys/bus/pci/devices/0000:05:00.0/current_link_speed','/sys/bus/pci/devices/0000:05:00.0/current_link_width']
out={'unix':time.time(),'files':{p:read(p) for p in paths},'iommu_group':os.path.realpath('/sys/bus/pci/devices/0000:05:00.0/iommu_group') if os.path.exists('/sys/bus/pci/devices/0000:05:00.0/iommu_group') else None}
p=base/'dpdk-source/drivers/net/mlx5/mlx5_ethdev.c'
out['source']=read(p);out['source_path']=str(p)
exe=shutil.which('ibv_devinfo')
out['ibv_devinfo_present']=bool(exe)
if exe:
 q=subprocess.run([exe,'-v','-d','mlx5_0'],text=True,capture_output=True,timeout=8)
 out['ibv_devinfo']={'exit':q.returncode,'stdout':q.stdout,'stderr':q.stderr}
print(json.dumps(out))
'''

c=connect('gnb')
try:
 i,o,e=c.exec_command('nice -n 19 taskset -c 0 python3 -',timeout=20)
 i.write(SCRIPT);i.flush();i.channel.shutdown_write()
 out=o.read().decode();err=e.read().decode();code=o.channel.recv_exit_status()
 result=json.loads(out);source=result.pop('source')
 if source:Path(__file__).with_name('mlx5_ethdev-current.c').write_text(source+'\n')
 result.update(exit=code,stderr=err)
 Path(__file__).with_name('gnb-queue-capability-readonly.json').write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps(result))
finally:c.close()
