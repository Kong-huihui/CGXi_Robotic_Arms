"""Bounded four-RX raw capture, with broadcast or zero-IQ gNB comparison."""
from pathlib import Path
from remote_ops import run
import argparse,shlex,time,json
p=argparse.ArgumentParser();p.add_argument('name');p.add_argument('--zero',action='store_true');p.add_argument('--banks',action='store_true');a=p.parse_args()
assert a.name.isalnum()
capture_exe='ue_iq_capture_banks' if a.banks else 'ue_iq_capture4'
r='/home/yuzhuo/fix_oran/hardware_migration_20261113'
u='/home/kong/fix_oran/hardware_migration_20261113'
def checked(role,cmd,timeout=30):
 x=run(role,cmd,timeout)
 assert x.get('exit')==0,x
 return x['stdout']
for role in ['gnb','ue']:
 assert not checked(role,'pgrep -x nr-softmodem; pgrep -x nr-uesoftmodem; pgrep -f "^/home/.*/private/(gnb_zero_iq_probe|ue_iq_capture4|ue_iq_capture_banks)"; true').strip()
# Release only unmapped files belonging to these bounded probes or own radio.
for role,root,prefix in [('gnb',r,'own-gnbmap_'),('ue',u,'iq80map_')]:
 code="""from pathlib import Path
prefix=PREFIX
for proc in Path('/proc').glob('[0-9]*'):
 try:
  assert '/dev/hugepages/'+prefix not in (proc/'maps').read_text(),proc
 except (FileNotFoundError,PermissionError,ProcessLookupError):pass
for f in Path('/dev/hugepages').glob(prefix+'*'):
 if f.name[len(prefix):].isdigit():
  assert f.is_file() and not f.is_symlink();f.unlink()
""".replace('PREFIX',repr(prefix))
 checked(role,'sudo -n python3 -c '+shlex.quote(code))
if a.zero:
 checked('gnb',f'test ! -e {r}/private/{a.name} && mkdir -m700 {r}/private/{a.name}')
 command=f'nohup sudo -n timeout -s INT -k 3 60 env LD_LIBRARY_PATH={r}/driver-source/OAI_IF:{r}/deps/lib taskset -c 8 {r}/private/gnb_zero_iq_probe -l 2,4,6 --main-lcore 2 -a 0000:05:00.0 --file-prefix own-gnb --socket-mem 2048 > {r}/private/{a.name}/radio.log 2>&1 < /dev/null & echo $!'
else:
 command=f'nohup sudo -n python3 {r}/scripts/radio_session.py gnb {a.name} --seconds 100 --driver rebuilt --tx-backoff 26 > {r}/private/{a.name}-launch.log 2>&1 < /dev/null & echo $!'
print('gNB launch',checked('gnb',command).strip(),flush=True)
time.sleep(15 if not a.zero else 6)
try:
 cmd=f'test ! -e {u}/private/{a.name} && mkdir -m 700 {u}/private/{a.name} && cd {u}/private/{a.name} && sudo -n timeout -s INT -k 3 30 env LD_LIBRARY_PATH={u}/driver-source/dpdkrf_v4/linux_drv/OAI_IF:{u}/deps/lib taskset -c 3 {u}/private/{capture_exe} -l 2,4,12 --main-lcore 2 -a 0000:06:00.0 -a 0000:06:00.1 --file-prefix iq80 --socket-mem 3072 > capture.log 2>&1; result=$?; tail -12 capture.log; exit $result'
 result=run('ue',cmd,40)
 print(result,flush=True)
 assert result.get('exit')==0,result
finally:
 if not a.zero:
  code=f"""from pathlib import Path
import os,signal
p=Path({r!r})/'private'/{a.name!r}/'supervisor.pid'
if p.exists():
 pid=int(p.read_text());args=(Path('/proc')/str(pid)/'cmdline').read_bytes().split(bytes([0]))
 assert {a.name.encode()!r} in args;os.kill(pid,signal.SIGTERM)
"""
  print(run('gnb','sudo -n python3 -c '+shlex.quote(code),20),flush=True)
 else:
  print('Zero-IQ probe exits at its 45-second bound; verify exit before next RF session.',flush=True)
