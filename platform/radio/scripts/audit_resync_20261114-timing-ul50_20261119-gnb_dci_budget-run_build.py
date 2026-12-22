from pathlib import Path
import json,shlex,sys
A=Path(__file__).resolve().parent;ROOT=A.parents[3];sys.path.insert(0,str(ROOT));import remote_ops
D='/home/yuzhuo/fix_oran/hardware_migration_20261113/private/gnb-dci-budget-20261119'
c=remote_ops.connect('gnb')
def run(cmd):
 _,o,e=c.exec_command(cmd,timeout=240);out=o.read().decode();err=e.read().decode();rc=o.channel.recv_exit_status()
 assert rc==0,str(rc)+' '+err[-2500:];return out
try:
 run('mkdir -m 700 '+shlex.quote(D));sf=c.open_sftp()
 for name in ('gNB_scheduler_ulsch.c','source-plan.json','budget_test.c','build_isolated.py'):sf.put(str(A/name),D+'/'+name);sf.chmod(D+'/'+name,0o600)
 sf.close()
 try:print(run('sudo -n python3 '+shlex.quote(D+'/build_isolated.py')))
 finally:
  raw=run('sudo -n cat '+shlex.quote(D+'/built-manifest.json'));(A/'built-manifest.json').write_bytes(raw.encode('utf-8'))
finally:c.close()
