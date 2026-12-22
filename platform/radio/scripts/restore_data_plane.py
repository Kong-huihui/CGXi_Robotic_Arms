"""Restore only this migration's saved runtime NIC and hugepage settings."""
from pathlib import Path
import json,os,subprocess,sys
assert os.geteuid()==0
root=Path(__file__).resolve().parents[1]
state=json.loads((root/'private/data_plane_before.json').read_text())
for p in Path('/proc').glob('[0-9]*'):
 try:
  if (p/'exe').resolve().name in ('nr-softmodem','nr-uesoftmodem','dpdk-testpmd'):
   raise RuntimeError('Stop RF/DPDK processes before restoring')
 except (FileNotFoundError,PermissionError): pass
def call(*args): subprocess.run(args,check=True)
if state['role']=='ue':
 for nic,v in state['interfaces'].items():
  assert nic in ('enp6s0f0','enp6s0f1') and v['pci'] in ('0000:06:00.0','0000:06:00.1')
  call('python3',str(root/'dpdk-source/usertools/dpdk-devbind.py'),'--bind='+v['driver'],v['pci'])
for nic,v in state['interfaces'].items():
 assert nic in ('enp5s0f0np0','enp6s0f0','enp6s0f1')
 call('ip','link','set',nic,'mtu',str(v['mtu']),'up' if v['up'] else 'down')
info={line.split(':')[0]:int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('HugePages_')}
if info['HugePages_Free']==info['HugePages_Total']:
 call('sysctl','-w','vm.nr_hugepages='+str(state['hugepages']))
else:
 print('NICs restored; hugepage allocation retained because pages are still in use')
print('Runtime restoration complete; no GRUB or firmware changes were made')
