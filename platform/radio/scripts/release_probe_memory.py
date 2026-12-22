"""Release only known, unmapped diagnostic hugepage files while UE RF is idle."""
import shlex
from remote_ops import connect

code='''from pathlib import Path
prefixes=('iqcheckmap_','ueobservemap_','uenormalmap_')
for p in Path('/proc').glob('[0-9]*'):
 try:
  assert (p/'comm').read_text().strip() not in ('nr-uesoftmodem','nr-softmodem')
  maps=(p/'maps').read_text()
  assert not any('/dev/hugepages/'+x in maps for x in prefixes),'Probe still mapped'
 except (FileNotFoundError,ProcessLookupError):pass
count=0
for prefix in prefixes:
 for f in Path('/dev/hugepages').glob(prefix+'*'):
  if f.name[len(prefix):].isdigit():
   assert f.is_file() and not f.is_symlink();f.unlink();count+=1
print('Released only unmapped probe hugepage files',count)
'''
client=connect('ue')
try:
    _,out,err=client.exec_command('sudo -n python3 -c '+shlex.quote(code),timeout=20)
    value=out.read().decode();error=err.read().decode()
    assert out.channel.recv_exit_status()==0,error
    print(value.strip())
finally:client.close()
