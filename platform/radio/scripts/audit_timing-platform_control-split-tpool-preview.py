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
import os,signal,time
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
  deadline=time.monotonic()+20
  while proc.exists() and time.monotonic()<deadline:
   time.sleep(.2)
  assert not proc.exists(), 'Owned supervisor still stopping; do not start another session'
  print('Owned supervisor exited',NAME)
""".replace('ROOT',repr(ROOTS[role])).replace('NAME',repr(name))
 return call(role,'sudo -n python3 -c '+shlex.quote(code))
p=argparse.ArgumentParser()
p.add_argument('action',choices=['start','stop','status','logs'])
p.add_argument('name',nargs='?',default='')
p.add_argument('--seconds',type=int,default=600)
p.add_argument('--security',choices=['nea0','nea2'],default='nea2')
p.add_argument('--driver',choices=['installed','rebuilt'],default='installed')
p.add_argument('--ue-driver',choices=['installed','rebuilt'])
p.add_argument('--iq-diagnostics',action='store_true')
p.add_argument('--mlx5-safe',action='store_true')
p.add_argument('--packet-lead',type=int,default=64)
p.add_argument('--tx-backoff',type=int,default=36)
p.add_argument('--rx-shift',type=int,default=0)
p.add_argument('--rx-headroom',action='store_true')
p.add_argument('--rx-after-sync-shift',type=int,choices=range(5))
p.add_argument('--dl-min-mcs',type=int,default=0)
p.add_argument('--min-rxtxtime',type=int,choices=[6,8],default=6)
p.add_argument('--rxgain',type=int,default=30)
p.add_argument('--ue-reference',action='store_true')
p.add_argument('--gnb-reference',action='store_true')
p.add_argument('--burst-tx',action='store_true')
p.add_argument('--cont-fo-comp',type=int,choices=[0,1],default=0)
p.add_argument('--ue-wide-cpus',action='store_true')
p.add_argument('--gnb-ru-cpus',action='store_true')
p.add_argument('--gnb-thread-pool',choices=['14,15','2,14'],default='14,15',help='Owned gNB only: retain two workers, optionally split across physical P cores')
p.add_argument('--force-dl-64qam',action='store_true')
p.add_argument('--tx-generation-diag',action='store_true')
p.add_argument('--poll-diag',action='store_true')
p.add_argument('--quiet-hotpath',action='store_true')
p.add_argument('--siso-copy-mode',choices=['off','rx-skip','tx-zero','both'],default='off')
p.add_argument('--rx-burst-limit',type=int,choices=[8,16,32,64],default=64)
p.add_argument('--dpdk-haswell',action='store_true')
p.add_argument('--pcore-workers',action='store_true')
p.add_argument('--oai-timing',action='store_true')
p.add_argument('--mac-lock-diag',action='store_true')
p.add_argument('--mac-rate-diag',action='store_true')
p.add_argument('--ue-rx-generation-diag',action='store_true')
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
   driver=a.ue_driver if role=='ue' and a.ue_driver else a.driver
   command=f'nohup sudo -n python3 {r}/scripts/radio_session.py {role} {a.name} --seconds {a.seconds} --security {a.security} --driver {driver} > {r}/private/{a.name}-launch.log 2>&1 < /dev/null & echo $!'
   if a.iq_diagnostics: command=command.replace(' > ', ' --iq-diagnostics > ',1)
   if a.mlx5_safe and role=='gnb': command=command.replace(' > ', ' --mlx5-safe > ',1)
   if role=='gnb': command=command.replace(' > ',f' --packet-lead {a.packet_lead} --tx-backoff {a.tx_backoff} --dl-min-mcs {a.dl_min_mcs} > ',1)
   if role=='gnb' and a.min_rxtxtime!=6: command=command.replace(' > ',f' --min-rxtxtime {a.min_rxtxtime} > ',1)
   if role=='ue': command=command.replace(' > ',f' --rx-shift {a.rx_shift} --rxgain {a.rxgain} > ',1)
   if role=='ue' and a.rx_headroom: command=command.replace(' > ',' --rx-headroom > ',1)
   if role=='ue' and a.rx_after_sync_shift is not None: command=command.replace(' > ',f' --rx-after-sync-shift {a.rx_after_sync_shift} > ',1)
   if role=='ue' and a.ue_reference: command=command.replace(' > ',' --ue-reference > ',1)
   if role=='gnb' and a.gnb_reference: command=command.replace(' > ',' --gnb-reference > ',1)
   if a.burst_tx: command=command.replace(' > ',' --burst-tx > ',1)
   if role=='ue' and a.cont_fo_comp: command=command.replace(' > ',f' --cont-fo-comp {a.cont_fo_comp} > ',1)
   if role=='ue' and a.ue_wide_cpus: command=command.replace(' > ',' --ue-wide-cpus > ',1)
   if role=='gnb' and a.gnb_ru_cpus: command=command.replace(' > ',' --gnb-ru-cpus > ',1)
   if role=='gnb' and a.gnb_thread_pool!='14,15': command=command.replace(' > ',f' --gnb-thread-pool {a.gnb_thread_pool} > ',1)
   if a.pcore_workers: command=command.replace(' > ',' --pcore-workers > ',1)
   if role=='ue' and a.ue_rx_generation_diag: command=command.replace(' > ',' --ue-rx-generation-diag > ',1)
   if role=='gnb' and a.mac_lock_diag: command=command.replace(' > ',' --mac-lock-diag > ',1)
   if role=='gnb' and a.mac_rate_diag: command=command.replace(' > ',' --mac-rate-diag > ',1)
   if role=='gnb' and a.oai_timing: command=command.replace(' > ',' --oai-timing > ',1)
   if a.dpdk_haswell: command=command.replace(' > ',' --dpdk-haswell > ',1)
   if role=='gnb': command=command.replace(' > ',f' --rx-burst-limit {a.rx_burst_limit} > ',1)
   if role=='gnb' and a.quiet_hotpath: command=command.replace(' > ',' --quiet-hotpath > ',1)
   if role=='gnb' and a.siso_copy_mode!='off': command=command.replace(' > ',f' --siso-copy-mode {a.siso_copy_mode} > ',1)
   if role=='gnb' and a.poll_diag: command=command.replace(' > ',' --poll-diag > ',1)
   if role=='gnb' and a.tx_generation_diag: command=command.replace(' > ',' --tx-generation-diag > ',1)
   if role=='gnb' and a.force_dl_64qam: command=command.replace(' > ',' --force-dl-64qam > ',1)
   print(role,'supervisor launch',call(role,command).strip(),flush=True)
   if role=='gnb':
    time.sleep(15)
    if call(role,f'sudo -n test -f {r}/private/{a.name}/session.json && echo EXITED || true').strip():
     raise RuntimeError('gNB exited during startup; inspect retained logs')
  attach_deadline=time.monotonic()+a.attach_wait
  while time.monotonic()<attach_deadline:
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
