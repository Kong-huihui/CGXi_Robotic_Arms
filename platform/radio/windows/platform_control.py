"""Direct Windows-to-host control for the isolated radio migration."""
import argparse,json,re,shlex,time
from remote_ops import run
ROOTS={'gnb':'/home/yuzhuo/fix_oran/hardware_migration_20261113','ue':'/home/kong/fix_oran/hardware_migration_20261113'}
def call(role,cmd,timeout=30):
 r=run(role,cmd,timeout)
 if r.get('exit')!=0: raise RuntimeError(str(r))
 return r['stdout']
def stop(role,name):
 code="""from pathlib import Path
import os,signal
r=Path(ROOT)/'private'/NAME
p=r/'supervisor.pid'
if p.exists():
 pid=int(p.read_text())
 proc=Path('/proc')/str(pid)
 if proc.exists():
  args=(proc/'cmdline').read_bytes().split(bytes([0]))
  assert str(Path(ROOT)/'scripts/radio_session.py').encode() in args and NAME.encode() in args
  os.kill(pid,signal.SIGTERM)
  print('Stop requested for owned session',NAME)
""".replace('ROOT',repr(ROOTS[role])).replace('NAME',repr(name))
 return call(role,'sudo -n python3 -c '+shlex.quote(code))
p=argparse.ArgumentParser()
p.add_argument('action',choices=['start','stop','status','logs'])
p.add_argument('name',nargs='?',default='')
p.add_argument('--seconds',type=int,default=600)
p.add_argument('--security',choices=['nea0','nea2'],default='nea2')
p.add_argument('--driver',choices=['installed','rebuilt'],default='installed')
p.add_argument('--iq-diagnostics',action='store_true')
p.add_argument('--mlx5-safe',action='store_true')
p.add_argument('--packet-lead',type=int,default=64)
p.add_argument('--attach-wait',type=int,default=60)
a=p.parse_args()
if a.action!='status': assert re.fullmatch('[A-Za-z0-9_-]+',a.name)
if a.action=='status':
 for role in ROOTS:
  print(role,call(role,'hostname; ip -br addr; ps -eo pid,comm | grep -E "nr-(ue)?softmodem" || true'))
elif a.action=='logs':
 for role,r in ROOTS.items(): print(role,call(role,f'sudo -n python3 {r}/scripts/inspect_radio.py {a.name}'))
elif a.action=='stop':
 for role in ['ue','gnb']: print(role,stop(role,a.name))
else:
 assert 60<=a.seconds<=7200
 assert 15<=a.attach_wait<=240
 for role,r in ROOTS.items():
  assert not call(role,'pgrep -x nr-softmodem; pgrep -x nr-uesoftmodem; true').strip(),'RF process already running'
  assert call(role,f'sudo -n test ! -e {r}/private/{a.name} && echo NEW').strip()=='NEW'
 assert not call('ue','ip -o -4 addr show oaitun_ue1 2>/dev/null || true').strip(),'Stale UE tunnel must be investigated'
 try:
  for role,r in ROOTS.items():
   command=f'nohup sudo -n python3 {r}/scripts/radio_session.py {role} {a.name} --seconds {a.seconds} --security {a.security} --driver {a.driver} > {r}/private/{a.name}-launch.log 2>&1 < /dev/null & echo $!'
   if a.iq_diagnostics: command=command.replace(' > ', ' --iq-diagnostics > ',1)
   if a.mlx5_safe and role=='gnb': command=command.replace(' > ', ' --mlx5-safe > ',1)
   if role=='gnb': command=command.replace(' > ',f' --packet-lead {a.packet_lead} > ',1)
   print(role,'supervisor launch',call(role,command).strip(),flush=True)
   if role=='gnb':
    time.sleep(15)
    if call(role,f'sudo -n test -f {r}/private/{a.name}/session.json && echo EXITED || true').strip():
     raise RuntimeError('gNB exited during startup; inspect retained logs')
  for _ in range(a.attach_wait):
   for role,r in ROOTS.items():
    if call(role,f'sudo -n test -f {r}/private/{a.name}/session.json && echo EXITED || true').strip():
     raise RuntimeError(role+' exited during startup; inspect retained logs')
   addr=call('ue','ip -o -4 addr show oaitun_ue1 2>/dev/null || true')
   if '10.45.' in addr:
    print('PDU_SESSION_READY',addr.strip(),flush=True)
    break
   time.sleep(1)
  else: raise RuntimeError('No UE PDU session in startup window; inspect retained logs')
 except BaseException:
  for role in ['ue','gnb']:
   try: print(role,stop(role,a.name),flush=True)
   except Exception as exc: print('Stop check:',exc,flush=True)
  raise
