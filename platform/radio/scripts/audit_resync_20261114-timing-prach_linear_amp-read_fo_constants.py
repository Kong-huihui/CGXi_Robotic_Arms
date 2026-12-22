"""Explicit read-only ELF constants from sealed old 3e stage; never executes it."""
from pathlib import Path
import argparse,json,sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]));import remote_ops
SCRIPT=r'''
from pathlib import Path
import hashlib,json,struct
p=Path('/home/kong/fix_oran/hardware_migration_20261113/private/ue-sync-private-iq-20261114T093012/stage/nr-uesoftmodem')
raw=p.read_bytes();h=hashlib.sha256(raw).hexdigest()
assert h=='3e7be767665a241c3ad25e91808d091774ccbb4baf9b4a8e742ae02487597031'
assert raw[:6]==b'\x7fELF\x02\x01'
phoff=struct.unpack_from('<Q',raw,32)[0];entsize,count=struct.unpack_from('<HH',raw,54)
assert entsize==56
loads=[]
for i in range(count):
 kind,flags,off,va,pa,filesz,memsz,align=struct.unpack_from('<IIQQQQQQ',raw,phoff+i*entsize)
 if kind==1:loads.append((off,va,filesz,flags))
rows=[]
for addr in (0x6084d0,0x608298,0x6085f8):
 matches=[r for r in loads if r[1]<=addr and addr+8<=r[1]+r[2]];assert len(matches)==1
 off,va,size,flags=matches[0];pos=off+addr-va
 value=struct.unpack_from('<d',raw,pos)[0]
 rows.append({'virtual_address':hex(addr),'file_offset':pos,'double':value,'load_flags':flags})
print(json.dumps({'status':'read_only_sealed_ELF','path':str(p),'sha256':h,'constants':rows}))
'''
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args()
 if not a.execute:print('local_plan_no_network')
 else:
  c=remote_ops.connect('ue')
  try:
   i,o,e=c.exec_command('sudo -n python3 -B -',timeout=30);i.write(SCRIPT);i.flush();i.channel.shutdown_write()
   raw=o.read();err=e.read().decode(errors='replace');rc=o.channel.recv_exit_status();assert rc==0,err
   r=json.loads(raw);(HERE/'active3e-fo-constants.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8',newline='\n');print(json.dumps(r))
  finally:c.close()
