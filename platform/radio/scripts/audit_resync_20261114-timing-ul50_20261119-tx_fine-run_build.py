from pathlib import Path
import json,shlex,sys
A=Path(__file__).resolve().parent;ROOT=A.parents[3];sys.path.insert(0,str(ROOT));import remote_ops
D='/home/kong/fix_oran/hardware_migration_20261113/private/ue-tx-fine-20261119'
c=remote_ops.connect('ue')
def run(cmd):
 _,o,e=c.exec_command(cmd,timeout=180);out=o.read().decode();err=e.read().decode();rc=o.channel.recv_exit_status()
 assert rc==0,str(rc)+' '+err[-2500:];return out
try:
 run('mkdir -m 700 '+shlex.quote(D));sf=c.open_sftp()
 for name in ('ue_tx_observer.h','switch_tx_fine.py','build_tx_fine.py'):sf.put(str(A/name),D+'/'+name);sf.chmod(D+'/'+name,0o600)
 sf.close();print(run('sudo -n python3 '+shlex.quote(D+'/build_tx_fine.py')))
 raw=run('sudo -n cat '+shlex.quote(D+'/build-result.json'));(A/'build-result.json').write_bytes(raw.encode())
 raw=run('sudo -n cat '+shlex.quote(D+'/adapter.patch'));(A/'adapter.patch').write_bytes(raw.encode())
finally:c.close()
