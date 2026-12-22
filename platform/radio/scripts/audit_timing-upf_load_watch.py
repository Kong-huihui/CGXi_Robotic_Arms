"""Preconnected, bounded read-only UPF worker observation during one owned RF case."""
import json
from pathlib import Path
import re
import shlex
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from remote_ops import connect

REMOTE = r'''
import json,os,sys,time
from pathlib import Path
root=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
session=sys.argv[1];work=root/'private'/session
upf=Path('/proc/3162');worker=upf/'task/3164'
cgroup='0::/system.slice/docker-cceffbfad76d2a7fbdad99fee88dbdea85fbc439ce1fef3e4679d6d5deb20cf4.scope'
os.sched_setscheduler(0,os.SCHED_OTHER,os.sched_param(0));os.nice(19);os.sched_setaffinity(0,{0,1})
def emit(d):
 d['wall_unix']=time.time();print(json.dumps(d),flush=True)
def start_ticks(p):return int((p/'stat').read_text().rsplit(')',1)[1].split()[19])
def upf_identity():
 assert str((upf/'exe').resolve())=='/opt/open5gs/bin/open5gs-upfd'
 assert start_ticks(upf)==2151 and start_ticks(worker)==2154
 assert (worker/'comm').read_text().strip()=='open5gs-upfd'
 assert (upf/'cgroup').read_text().strip()==cgroup
 assert os.readlink(upf/'ns/net')==os.readlink('/proc/1/ns/net')
 assert os.sched_getscheduler(3164)==os.SCHED_OTHER
 assert os.readlink(upf/'fd/8')=='socket:[17127]'
def gnb_identity():
 pid=int((work/'radio.pid').read_text());p=Path('/proc')/str(pid)
 assert (p/'exe').resolve()==(root/'ran/build-dpdkrf/nr-softmodem').resolve()
 assert (p/'cwd').resolve()==work
 return pid,start_ticks(p)
def thread(t):
 tid=int(t.name);f=(t/'stat').read_text().rsplit(')',1)[1].split()
 return {'tid':tid,'comm':(t/'comm').read_text().strip(),'start_ticks':int(f[19]),'state':f[0],'cpu':int(f[36]),'policy':os.sched_getscheduler(tid),'priority':os.sched_getparam(tid).sched_priority,'affinity':sorted(os.sched_getaffinity(tid)),'schedstat':[int(x) for x in (t/'schedstat').read_text().split()],'wchan':(t/'wchan').read_text().strip()}
upf_identity();emit({'phase':'ready','session':session,'wait_seconds':180,'sample_offsets_seconds':[0,20,40,60],'observer_cpus':[0,1],'observer_nice':19})
begin=time.monotonic();target=None
while time.monotonic()-begin<180:
 try:target=gnb_identity();break
 except (OSError,ValueError,AssertionError):time.sleep(.2)
if not target:emit({'phase':'end','reason':'target_wait_timeout'});raise SystemExit(2)
attached=time.monotonic();emit({'phase':'attached','session':session,'gnb_pid':target[0],'gnb_start_ticks':target[1]})
for offset in (0,20,40,60):
 remain=attached+offset-time.monotonic()
 if remain>0:time.sleep(remain)
 try:
  assert gnb_identity()==target
  upf_identity()
 except (OSError,ValueError,AssertionError):emit({'phase':'end','reason':'target_exited_or_changed','offset_seconds':offset});break
 gnb_threads=[]
 if offset in (20,60):
  for t in (Path('/proc')/str(target[0])/'task').iterdir():
   try:
    name=(t/'comm').read_text().strip()
    if name.startswith('GTPrx_') or name in ('pdcp_timer','RLC queue','PDCP data ind'):gnb_threads.append(thread(t))
   except OSError:pass
 udp=[]
 for family in ('udp','udp6'):
  for line in (upf/'net'/family).read_text().splitlines()[1:]:
   f=line.split()
   if len(f)>12 and f[9]=='17127':udp.append({'family':family,'local':f[1],'inode':17127,'queues_hex':f[4],'drops':int(f[12])})
 emit({'phase':'sample','session':session,'offset_seconds':offset,'elapsed_seconds':time.monotonic()-attached,'upf_worker':thread(worker),'upf_udp_socket':udp,'gnb_threads':gnb_threads})
else:emit({'phase':'end','reason':'complete'})
'''


def main():
    session=sys.argv[1];assert re.fullmatch('[A-Za-z0-9_-]+',session)
    output=Path(__file__).with_name(session+'-upf-loaded-'+str(int(time.time()))+'.jsonl')
    client=connect('gnb')
    try:
        client.get_transport().set_keepalive(10)
        incoming,outgoing,stderr=client.exec_command('sudo -n python3 -u - '+shlex.quote(session),timeout=260)
        incoming.write(REMOTE);incoming.flush();incoming.channel.shutdown_write()
        with output.open('x',encoding='utf-8') as stream:
            for line in outgoing:
                stream.write(line);stream.flush();d=json.loads(line)
                print(json.dumps({k:v for k,v in d.items() if k not in ('upf_worker','upf_udp_socket','gnb_threads')}),flush=True)
        error=stderr.read().decode(errors='replace');code=outgoing.channel.recv_exit_status()
        if error:output.with_suffix('.stderr.txt').write_text(error,encoding='utf-8')
        print(json.dumps({'exit':code,'output':str(output.resolve())}),flush=True)
    finally:client.close()


if __name__=='__main__':main()
