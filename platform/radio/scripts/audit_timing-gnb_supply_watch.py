"""Bounded read-only next-owned-gNB thread and UDP observer; no RF control."""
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
expected=root/'ran/build-dpdkrf/nr-softmodem'
session=sys.argv[1];work_expected=root/'private'/session
os.sched_setscheduler(0,os.SCHED_OTHER,os.sched_param(0));os.nice(19-os.getpriority(os.PRIO_PROCESS,0));os.sched_setaffinity(0,{0,1})
def emit(data):
 data['wall_unix']=time.time();print(json.dumps(data),flush=True)
def identity(pid):
 p=Path('/proc')/str(pid)
 assert (p/'exe').resolve()==expected.resolve()
 wd=(p/'cwd').resolve();assert wd==work_expected
 f=(p/'stat').read_text().rsplit(')',1)[1].split()
 return pid,int(f[19]),str(wd)
emit({'phase':'ready','session':session,'wait_seconds':180,'delay_seconds':20,'snapshots':3,'interval_seconds':10,'observer_cpus':sorted(os.sched_getaffinity(0)),'observer_nice':os.getpriority(os.PRIO_PROCESS,0)})
begin=time.monotonic();target=None
while time.monotonic()-begin<180:
 try:target=identity(int((work_expected/'radio.pid').read_text()))
 except (OSError,AssertionError,ValueError):pass
 if target:break
 time.sleep(.5)
if not target:emit({'phase':'end','reason':'timeout'});raise SystemExit(2)
pid,start,work=target;p=Path('/proc')/str(pid)
emit({'phase':'attached','pid':pid,'start_ticks':start,'workdir':work})
time.sleep(20)
for sample in range(3):
 try:assert identity(pid)==target
 except (OSError,AssertionError,ValueError):emit({'phase':'end','reason':'target_exited_or_changed','sample':sample});break
 rows=[]
 for t in sorted((p/'task').iterdir(),key=lambda x:int(x.name)):
  try:
   tid=int(t.name);f=(t/'stat').read_text().rsplit(')',1)[1].split()
   rows.append({'tid':tid,'comm':(t/'comm').read_text().strip(),'state':f[0],'cpu':int(f[36]),'start_ticks':int(f[19]),'policy':os.sched_getscheduler(tid),'priority':os.sched_getparam(tid).sched_priority,'affinity':sorted(os.sched_getaffinity(tid)),'schedstat':[int(v) for v in (t/'schedstat').read_text().split()],'wchan':(t/'wchan').read_text().strip()})
  except (OSError,ValueError):pass
 inodes=set()
 for fd in (p/'fd').iterdir():
  try:
   v=os.readlink(fd)
   if v.startswith('socket:['):inodes.add(v[8:-1])
  except OSError:pass
 sockets=[]
 for kind in ('udp','udp6'):
  for line in (p/'net'/kind).read_text().splitlines()[1:]:
   f=line.split()
   if len(f)>12 and f[9] in inodes:sockets.append({'family':kind,'local':f[1],'remote':f[2],'state':f[3],'tx_rx_queue_hex':f[4],'inode':f[9],'drops':int(f[12])})
 snmp=(p/'net/snmp').read_text().splitlines();udp={}
 for j,line in enumerate(snmp[:-1]):
  if line.startswith('Udp:') and not line.split()[1].isdigit():udp=dict(zip(line.split()[1:],[int(v) for v in snmp[j+1].split()[1:]]))
 emit({'phase':'snapshot','sample':sample,'pid':pid,'workdir':work,'threads':rows,'owned_udp_sockets':sockets,'netns_udp_snmp':udp,'netns_note':'SNMP is shared network namespace, not exclusively target'})
 if sample<2:time.sleep(10)
else:emit({'phase':'end','reason':'complete'})
'''

def main():
    session=sys.argv[1];assert re.fullmatch('[A-Za-z0-9_-]+',session)
    output=Path(__file__).with_name('gnb-supply-watch-'+session+'-'+str(int(time.time()))+'.jsonl')
    client=connect('gnb')
    try:
        client.get_transport().set_keepalive(10)
        incoming,outgoing,stderr=client.exec_command('sudo -n python3 -u - '+shlex.quote(session),timeout=240)
        incoming.write(REMOTE);incoming.flush();incoming.channel.shutdown_write()
        with output.open('x',encoding='utf-8') as stream:
            for line in outgoing:
                stream.write(line);stream.flush();data=json.loads(line)
                print(json.dumps({k:v for k,v in data.items() if k not in ('threads','owned_udp_sockets','netns_udp_snmp')}),flush=True)
        err=stderr.read().decode('utf-8',errors='replace');code=outgoing.channel.recv_exit_status()
        if err:output.with_suffix('.stderr.txt').write_text(err,encoding='utf-8')
        print(json.dumps({'exit':code,'output':str(output.resolve())}),flush=True)
    finally:client.close()

if __name__=='__main__':main()
