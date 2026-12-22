"""Apply the reviewed, backed-up transaction and synchronize local bound helpers."""
from pathlib import Path
import hashlib,json,shlex,sys
A=Path(__file__).resolve().parent;W=A.parents[1];sys.path.insert(0,str(W));from remote_ops import connect
D='/home/kong/fix_oran/hardware_migration_20261113/private/so101-online-ssb-20261119-v2';c=connect('ue')
def run(cmd):
 _,o,e=c.exec_command(cmd,timeout=90);out=o.read().decode();err=e.read().decode();rc=o.channel.recv_exit_status();assert rc==0,str(rc)+' '+err[-3000:];return out
try:
 run('mkdir -p '+shlex.quote(D+'/assets/scripts')+' '+shlex.quote(D+'/assets/configs'));sf=c.open_sftp()
 for p in [A/'install.py',A/'install-plan.json',*[x for x in (A/'assets').rglob('*') if x.is_file()]]:
  target=D+'/'+p.relative_to(A).as_posix();sf.put(str(p),target);sf.chmod(target,0o600)
 sf.close();cmd='sudo -n python3 '+shlex.quote(D+'/install.py')+' --plan-sha '+hashlib.sha256((A/'install-plan.json').read_bytes()).hexdigest()
 print(run(cmd));print(run(cmd+' --execute'))
 (A/'installation.json').write_text(run('sudo -n cat '+shlex.quote(D+'/installation.json')),encoding='utf-8')
 print('Installed registered blind UE receiver; RF is off')
finally:c.close()
