"""Restore this exact radio transaction while idle. Never starts RF or the robot."""
from pathlib import Path
import hashlib,json,shlex,sys
A=Path(__file__).resolve().parent;W=A.parents[1];sys.path.insert(0,str(W));from remote_ops import connect
p=json.loads((A/'install-plan.json').read_bytes());c=connect('ue')
try:
 cmd='sudo -n python3 '+shlex.quote(p['operation']+'/install.py')+' --plan-sha '+hashlib.sha256((A/'install-plan.json').read_bytes()).hexdigest()+' --restore --execute'
 _,o,e=c.exec_command(cmd,timeout=90);raw=o.read();assert o.channel.recv_exit_status()==0,e.read().decode();print(raw.decode())
 for local in (A/'control-before').glob('*.py'):(W/local.name).write_bytes(local.read_bytes())
 print('Exact radio files/controller helpers restored. Use --radio-profile baseline only after reviewing the previous sync failures. No RF started.')
finally:c.close()
