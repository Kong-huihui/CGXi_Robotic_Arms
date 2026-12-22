from remote_ops import run
import shlex,sys,time
sys.stdout.reconfigure(encoding='utf-8')
r='/home/yuzhuo/fix_oran/hardware_migration_20261113'
u='/home/kong/fix_oran/hardware_migration_20261113'
name='iq80'
for role in ['gnb','ue']:
 x=run(role,'pgrep -x nr-softmodem; pgrep -x nr-uesoftmodem; true',15)
 assert x.get('exit')==0 and not x['stdout'].strip(),x
command=f'nohup sudo -n python3 {r}/scripts/radio_session.py gnb {name} --seconds 120 --driver rebuilt --tx-backoff 26 > {r}/private/{name}-launch.log 2>&1 < /dev/null & echo $!'
print(run('gnb',command,15),flush=True)
time.sleep(15)
cmd=f'''test ! -e {u}/private/{name} && mkdir -m 700 {u}/private/{name} && cd {u}/private/{name} && sudo -n timeout -s INT -k 3 30 env LD_LIBRARY_PATH={u}/driver-source/dpdkrf_v4/linux_drv/OAI_IF:{u}/deps/lib taskset -c 3 {u}/private/ue_iq_capture -l 2,4,12 --main-lcore 2 -a 0000:06:00.0 -a 0000:06:00.1 --file-prefix iq80 --socket-mem 3072 > capture.log 2>&1; result=$?; tail -12 capture.log; exit $result'''
try:
 print(run('ue',cmd,40),flush=True)
finally:
 code=f'''from pathlib import Path
import os,signal
p=Path({r!r})/'private'/{name!r}/'supervisor.pid'
if p.exists():
 pid=int(p.read_text());args=(Path('/proc')/str(pid)/'cmdline').read_bytes().split(bytes([0]))
 assert {name.encode()!r} in args
 os.kill(pid,signal.SIGTERM)
'''
 print(run('gnb','sudo -n python3 -c '+shlex.quote(code),20))
