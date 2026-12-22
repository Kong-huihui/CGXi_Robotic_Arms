"""Persist negotiated PCIe links, topology and AER counters without host serial numbers."""
from remote_ops import connect
from pathlib import Path
import json,io
out={}
for role,pci,bridge in [('gnb','05:00.0','00:1d.0'),('ue','06:00.0','00:1c.4')]:
 c=connect(role)
 try:
  command=f'''sudo -n dmidecode -s baseboard-manufacturer; sudo -n dmidecode -s baseboard-product-name; sudo -n lspci -s {pci} -vv | grep -E 'LnkCap:|LnkSta:|DevSta:|UESta:|CESta:|MaxPayload|MaxReadReq'; sudo -n lspci -s {bridge} -vv | grep -E 'LnkCap:|LnkSta:'; lspci -t; for f in /sys/bus/pci/devices/0000:{pci}/aer_dev_*; do echo "$f"; cat "$f"; done'''
  _,stdout,stderr=c.exec_command(command,timeout=20)
  out[role]={'pci':pci,'upstream_bridge':bridge,'observed':stdout.read().decode(),'error':stderr.read().decode()}
  assert stdout.channel.recv_exit_status()==0
 finally:c.close()
out['user_report']='gNB adapter moved from supplier x16 slot to own x4 slot; UE inserted in x16-length slot. Both currently negotiate x4.'
out['interpretation']='Nominal per-direction PCIe payload capacity after encoding but before TLP overhead: gNB ~63.0 Gbps, UE 16.0 Gbps. No measured AER counter increments can be inferred from a single snapshot.'
content=(json.dumps(out,indent=2)+'\n').encode()
Path('evidence').mkdir(exist_ok=True)
Path('evidence/pcie-link-check.json').write_bytes(content)
c=connect('gnb')
try:c.open_sftp().putfo(io.BytesIO(content),'/home/yuzhuo/fix_oran/hardware_migration_20261113/evidence/pcie-link-check.json')
finally:c.close()
print('Saved PCIe negotiated-link evidence')
