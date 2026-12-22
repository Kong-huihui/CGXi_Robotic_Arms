"""Execute the reviewed11-file transaction, then synchronize controller helpers."""
from pathlib import Path
import hashlib,json,shlex,sys
A=Path(__file__).resolve().parent;ROOT=A.parents[3];sys.path.insert(0,str(ROOT));import remote_ops
D='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/gnb-dci-budget-20261119'
p=json.loads((A/'install-plan.json').read_bytes());c=remote_ops.connect('gnb')
def run(cmd):
 _,o,e=c.exec_command(cmd,timeout=90);out=o.read().decode();err=e.read().decode();rc=o.channel.recv_exit_status()
 assert rc==0,str(rc)+' '+err[-3000:];return out
try:
 run('mkdir -p '+shlex.quote(D+'/assets/scripts')+' '+shlex.quote(D+'/assets/candidates/rlc-poll-highest-v2-ul-dci-budget01'))
 sf=c.open_sftp()
 for path in [A/'install.py',A/'install-plan.json',*[x for x in (A/'assets').rglob('*') if x.is_file()]]:
  target=D+'/'+path.relative_to(A).as_posix();sf.put(str(path),target);sf.chmod(target,0o600)
 sf.close();cmd='sudo -n python3 '+shlex.quote(D+'/install.py')+' --plan-sha '+hashlib.sha256((A/'install-plan.json').read_bytes()).hexdigest()
 print(run(cmd));print(run(cmd+' --execute'))
 (A/'installation.json').write_text(run('sudo -n cat '+shlex.quote(D+'/installation.json')),encoding='utf-8')
 for path in (A/'assets/scripts').glob('*.py'):(ROOT/path.name).write_bytes(path.read_bytes())
 print('Controller helpers synchronized; RF still OFF')
finally:c.close()
