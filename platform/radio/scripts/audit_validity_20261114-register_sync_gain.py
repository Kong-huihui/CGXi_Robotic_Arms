"""Register the reviewed installed main and sources; never start RF."""
import hashlib
import json
from pathlib import Path
import shlex
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect

root='/home/kong/fix_oran/hardware_migration_20261113'
folder=Path('audit_resync_20261114/timing/sync_private_iq')
installed=json.loads((folder/'installed-manifest.json').read_text())
assert installed['status']=='installed_default_off_RF_off' and installed['protected_unchanged']
files={name:item['sha256'] for name,item in installed['after'].items()}
resync='90c95772dd3fefae15018d56980d27e7175c7d0e4c4be30ebd2d6c0cc0e45461'
files[root+'/ran/executables/nr-ue.c']=resync
item={'schema':1,'mode':'sync-private-copy-x2-business-rx1','gain':2,'files':files,
      'resync_source_sha256':resync,'build_manifest_sha256':installed['build_manifest_sha256'],
      'operation':installed['operation'],'default_without_flag':'OFF',
      'scope':'Whole synchronization-private IQ copy x2; business RX1, original thresholds and CRC retained; no RF SNR improvement claim'}
data=(json.dumps(item,indent=2)+'\n').encode();(folder/'live-registry.json').write_bytes(data)
code=r'''from pathlib import Path
import hashlib,json,os
root=Path(ROOT);item=ITEM;data=DATA
for proc in Path('/proc').glob('[0-9]*'):
 try:
  assert (proc/'comm').read_text().strip() not in ('nr-softmodem','nr-uesoftmodem')
  assert not any(Path(x.decode(errors='replace')).name=='radio_session.py' for x in (proc/'cmdline').read_bytes().split(b'\0') if x)
 except (FileNotFoundError,ProcessLookupError):pass
for name,digest in item['files'].items():
 p=Path(name);assert p.is_relative_to(root) and p.resolve()==p and not p.is_symlink()
 assert hashlib.sha256(p.read_bytes()).hexdigest()==digest,name
target=root/'configs/ue-sync-iq-gain2-registry.json'
assert not target.exists() and not target.is_symlink()
with target.open('xb') as stream:stream.write(data)
print(json.dumps({'registered':True,'registry_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'RF_started':False}))
'''.replace('ROOT',repr(root)).replace('ITEM',repr(item)).replace('DATA',repr(data))
client=connect('ue')
try:
    _,out,err=client.exec_command('sudo -n python3 -c '+shlex.quote(code),timeout=25)
    value=out.read().decode();error=err.read().decode();assert out.channel.recv_exit_status()==0,error
    receipt=json.loads(value);assert receipt['registry_sha256']==hashlib.sha256(data).hexdigest()
    (folder/'registration-result.json').write_text(json.dumps(receipt,indent=2)+'\n');print(value.strip())
finally:client.close()
