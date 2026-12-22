"""Install or restore the UE receiver-setting verifier while the radio is idle."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shlex
import sys

HERE=Path(__file__).resolve().parent
WORK=HERE.parents[1]
sys.path.insert(0,str(WORK))
from remote_ops import connect

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--restore',action='store_true')
opt=parser.parse_args()
old='e8b97f177a62597af1bf2ad3ba3f080e9ea34564ea5d9c7d241a322acb5d7092'
data=(HERE/'rx18-ue_software_fo.py').read_bytes().replace(b'\r\n',b'\n')
new=hashlib.sha256(data).hexdigest()
code=f"""
from pathlib import Path
import base64,hashlib,os,shutil
root=Path('/home/kong/fix_oran/hardware_migration_20261113')
p=root/'scripts/ue_software_fo.py'
saved=root/'private/so101_rx18_verifier_before.py'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def idle():
 for f in Path('/proc').glob('[0-9]*/comm'):
  try:
   if f.read_text().strip()=='nr-uesoftmodem':raise RuntimeError('Active radio')
  except FileNotFoundError:pass
idle()
assert p.resolve()==p and sha(p)=={(new if opt.restore else old)!r}
if not saved.exists():shutil.copy2(p,saved)
assert sha(saved)=={old!r}
temp=p.with_name('.so101_fo_'+str(os.getpid()))
try:
 with temp.open('xb') as out:out.write(saved.read_bytes() if {opt.restore!r} else base64.b64decode({base64.b64encode(data).decode()!r}))
 shutil.copystat(p,temp)
 os.chown(temp,p.stat().st_uid,p.stat().st_gid)
 assert sha(temp)=={(old if opt.restore else new)!r}
 idle()
 os.replace(temp,p)
finally:temp.unlink(missing_ok=True)
"""
c=connect('ue')
try:
 _,o,e=c.exec_command('sudo -n python3 -c '+shlex.quote(code),timeout=15)
 o.read()
 assert o.channel.recv_exit_status()==0,e.read().decode()
 receipt=dict(before=old,after=new,restored=opt.restore)
 (HERE/('rx-verifier-restoration.json' if opt.restore else 'rx-verifier-install.json')).write_text(json.dumps(receipt)+'\n')
 print(json.dumps(receipt))
finally:c.close()
