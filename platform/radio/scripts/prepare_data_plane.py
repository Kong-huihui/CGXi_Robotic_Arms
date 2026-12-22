"""Runtime-only NIC/hugepage setup; never touch the management interface."""
from pathlib import Path
import os, json, subprocess, sys
role=sys.argv[1]
assert os.geteuid()==0 and role in ('gnb','ue')
user='yuzhuo' if role=='gnb' else 'kong'
root=Path('/home')/user/'fix_oran/hardware_migration_20261113'
interfaces=['enp5s0f0np0'] if role=='gnb' else ['enp6s0f0','enp6s0f1']
pcis=['0000:05:00.0'] if role=='gnb' else ['0000:06:00.0','0000:06:00.1']
management='enp4s0' if role=='gnb' else 'enp5s0'
def cmd(*args):
 return subprocess.check_output(args,text=True).strip()
for proc in Path('/proc').glob('[0-9]*'):
 try:
  if (proc/'exe').resolve().name in ('nr-softmodem','nr-uesoftmodem'):
   raise RuntimeError('An RF process is already running')
 except (PermissionError,FileNotFoundError): pass
assert management in cmd('ip','route','get','10.249.26.1')
state={'role':role,'interfaces':{},'hugepages':int(Path('/proc/sys/vm/nr_hugepages').read_text())}
for nic,pci in zip(interfaces,pcis):
 assert (Path('/sys/class/net')/nic/'device').resolve().name==pci
 addr=json.loads(cmd('ip','-j','addr','show',nic))[0]
 assert not any(x['family']=='inet' for x in addr['addr_info']), 'Refuse NIC with IPv4 address'
 assert not cmd('ip','route','show','dev',nic), 'Refuse routed NIC'
 state['interfaces'][nic]={'pci':pci,'mtu':addr['mtu'],'up':'UP' in addr['flags'],
  'driver':(Path('/sys/bus/pci/devices')/pci/'driver').resolve().name}
 if role=='ue':
  group=(Path('/sys/bus/pci/devices')/pci/'iommu_group'/'devices')
  assert group.exists() and {p.name for p in group.iterdir()}.issubset(set(pcis))
saved=root/'private/data_plane_before.json'
if not saved.exists(): saved.write_text(json.dumps(state,indent=2)+'\n')
assert int(next(line.split()[1] for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemAvailable:'))) > 6*1024*1024
cmd('sysctl','-w','vm.nr_hugepages='+str(max(2048,state['hugepages'])))
assert int(Path('/proc/sys/vm/nr_hugepages').read_text())>=2048
assert 'hugetlbfs' in cmd('findmnt','-n','-o','FSTYPE','/dev/hugepages')
if role=='gnb':
 assert state['interfaces'][interfaces[0]]['driver']=='mlx5_core'
 cmd('ip','link','set',interfaces[0],'mtu','9000','up')
 cmd('ethtool','-s',interfaces[0],'speed','40000','duplex','full','autoneg','off')
else:
 cmd('modprobe','vfio-pci')
 for nic in interfaces: cmd('ip','link','set',nic,'down')
 cmd('python3',str(root/'dpdk-source/usertools/dpdk-devbind.py'),'--bind=vfio-pci',*pcis)
assert management in cmd('ip','route','get','10.249.26.1')
print('Prepared guarded data-plane configuration:',role)
print(cmd('python3',str(root/'dpdk-source/usertools/dpdk-devbind.py'),'--status-dev','net'))
