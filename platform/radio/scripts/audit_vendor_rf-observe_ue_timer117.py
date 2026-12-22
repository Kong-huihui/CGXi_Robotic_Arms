"""One pre-established read-only UE SSH session, two bounded thread snapshots."""
from pathlib import Path
import argparse,base64,json,re,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect
p=argparse.ArgumentParser();p.add_argument('case',nargs='?',default='timer117');a=p.parse_args()
assert re.fullmatch('[A-Za-z0-9_-]+',a.case)
script=r'''
from pathlib import Path
import json,os,time
root=Path('/home/kong/fix_oran/hardware_migration_20261113')
case=CASE_LITERAL;work=root/'private'/case
assert os.geteuid()==0,'Owned session directory is root0700; observer requires sudo for read access'
print(json.dumps({'event':'ready','unix':time.time(),'monotonic':time.monotonic(),'case':case,'writes_to_remote_files':False}),flush=True)
def stat(task):
 s=(task/'stat').read_text();f=s.rsplit(')',1)[1].split()
 return {'state':f[0],'ppid':int(f[1]),'utime':int(f[11]),'stime':int(f[12]),'priority':int(f[15]),'nice':int(f[16]),'start_ticks':int(f[19]),'cpu':int(f[36]),'rt_priority':int(f[37]),'stat_policy':int(f[38])}
deadline=time.monotonic()+240
while time.monotonic()<deadline:
 try:
  pid=int((work/'radio.pid').read_text());proc=Path('/proc')/str(pid)
  exe=(proc/'exe').resolve(strict=True)
  assert exe.name=='nr-uesoftmodem' and exe.is_relative_to(root)
  assert (proc/'cwd').resolve(strict=True)==work
  identity=stat(proc)['start_ticks'];break
 except (FileNotFoundError,ValueError):time.sleep(.2)
else:raise RuntimeError('No verified requested process within240s')
start=time.monotonic()
print(json.dumps({'event':'process_verified','pid':pid,'exe':str(exe),'unix':time.time(),'start_ticks':identity}),flush=True)
def thread(task):
 d=stat(task);tid=int(task.name)
 d.update(tid=tid,comm=(task/'comm').read_text().strip(),affinity=sorted(os.sched_getaffinity(tid)),policy=os.sched_getscheduler(tid),sched_priority=os.sched_getparam(tid).sched_priority,wchan=(task/'wchan').read_text().strip())
 d['schedstat']=[int(x) for x in (task/'schedstat').read_text().split()]
 d['sched_fields']=[line.strip() for line in (task/'sched').read_text().splitlines() if any(k in line for k in ['se.sum_exec_runtime','nr_switches','nr_voluntary_switches','nr_involuntary_switches','se.statistics.wait_sum','se.statistics.wait_count','se.statistics.wait_max'])]
 return d
for delay in [20,40]:
 while time.monotonic()<start+delay:time.sleep(min(.25,start+delay-time.monotonic()))
 assert stat(proc)['start_ticks']==identity and (proc/'cwd').resolve(strict=True)==work
 begun=time.monotonic();threads=[]
 for task in (proc/'task').iterdir():
  try:threads.append(thread(task))
  except (FileNotFoundError,ProcessLookupError):pass
 targets=[t for t in threads if t['comm'] in ['pdcp_timer','RLC queue','PDCP data ind']]
 relevant={t['cpu'] for t in targets}
 for t in targets:
  if len(t['affinity'])==1:relevant.update(t['affinity'])
 peers=[]
 for process in Path('/proc').glob('[0-9]*'):
  if process==proc:continue
  try:
   for task in (process/'task').iterdir():
    try:
     s=stat(task)
     if s['cpu'] in relevant:
      d=thread(task);d['pid']=int(process.name);peers.append(d)
    except (FileNotFoundError,PermissionError,ProcessLookupError):pass
  except (FileNotFoundError,PermissionError,ProcessLookupError):pass
 peers.sort(key=lambda t:t['schedstat'][0],reverse=True)
 print(json.dumps({'event':'snapshot','pid':pid,'case':case,'delay_seconds':delay,'elapsed_seconds':begun-start,'unix':time.time(),'duration_seconds':time.monotonic()-begun,'threads':threads,'relevant_cpus':sorted(relevant),'peer_total':len(peers),'peers':peers[:120]}),flush=True)
print(json.dumps({'event':'complete','unix':time.time()}),flush=True)
'''.replace('CASE_LITERAL',repr(a.case))
out=Path(__file__).with_name(a.case+'_ue_thread_observer.jsonl')
c=connect('ue');c.get_transport().set_keepalive(10)
try:
 encoded=base64.b64encode(script.encode()).decode()
 _,stdout,stderr=c.exec_command("sudo -n python3 -u -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",timeout=310)
 with out.open('w',encoding='utf-8') as f:
  for line in stdout:
   f.write(line);f.flush()
   item=json.loads(line)
   print(json.dumps({k:v for k,v in item.items() if k not in ['threads','peers']}) if item['event']!='snapshot' else json.dumps({'event':'snapshot','delay':item['delay_seconds'],'threads':len(item['threads']),'duration':item['duration_seconds'],'relevant_cpus':item['relevant_cpus']}),flush=True)
 error=stderr.read().decode();code=stdout.channel.recv_exit_status()
 print(json.dumps({'exit':code,'stderr':error}),flush=True)
 (out.with_suffix('.status.json')).write_text(json.dumps({'exit':code,'stderr':error}),encoding='utf-8')
finally:c.close()
