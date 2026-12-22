"""Plan by default; --execute runs one bounded1Hz TCP/BBR read-only observer.

Original PHY-agent helpers are untouched. No RF start, settings or payload I/O.
"""
import argparse
import json
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from remote_ops import connect

REMOTE = r'''
import json,os,pathlib,re,subprocess,time
TCP_INFO_CODE
case=CASE
radio_case=RADIO_CASE
track_udp=TRACK_UDP
track_tcp_info=True
capture_s=CAPTURE_SECONDS
start_timeout_s=START_TIMEOUT_SECONDS
base=pathlib.Path('/home/yuzhuo/fix_oran/hardware_migration_20261113/private')/radio_case
def emit(v):print(json.dumps(v),flush=True)
def snap():
 out={}
 for name in ['snmp','netstat']:
  try:out[name]=pathlib.Path('/proc/net/'+name).read_text()
  except OSError as e:out[name]=str(e)
 return out
def sockets():
 try:
  p=subprocess.run(['ss','-Htinp','sport = :55231'],capture_output=True,text=True,timeout=2)
  rows=p.stdout.splitlines();keep=[]
  for i,l in enumerate(rows):
   if re.search(r'\b10\.45\.0\.1:55231\s',l):
    keep.append(l)
    if i+1<len(rows)and rows[i+1].startswith((' ','\t')):keep.append(rows[i+1])
  return '\n'.join(keep),p.returncode,p.stderr
 except subprocess.TimeoutExpired:return '',124,'ss timeout'
def udp_snapshot():
 if not track_udp:return {}
 try:
  p=subprocess.run(['ss','-Huanmpe','sport = :2152'],capture_output=True,text=True,timeout=2)
  try:radio_pid=int((base/'radio.pid').read_text().strip())
  except (OSError,ValueError):radio_pid=-1
  rows=p.stdout.splitlines();keep=[];inodes=set();owners={}
  for i,line in enumerate(rows):
   pids=[int(v)for v in re.findall(r'pid=(\d+)',line)]
   allowed=[]
   for pid in pids:
    try:
     proc=pathlib.Path('/proc')/str(pid)
     exe=os.readlink(proc/'exe');uid=proc.stat().st_uid
     permitted=(pid==radio_pid and exe.startswith('/home/yuzhuo/fix_oran/hardware_migration_20261113/')) or (pid in [3162,3157] and uid==0 and pathlib.Path(exe).name in ['open5gs-upfd','open5gs-smfd'])
     if permitted:
      allowed.append(pid);owners[str(pid)]={'exe':exe,'uid':uid,'netns':os.readlink(proc/'ns/net')}
    except OSError:pass
   if not allowed:continue
   keep.append(line)
   if i+1<len(rows)and rows[i+1].startswith((' ','\t')):keep.append(rows[i+1])
   inodes.update(re.findall(r'ino:(\d+)',line))
  proc_udp={}
  for name in ['udp','udp6']:
   lines=pathlib.Path('/proc/net/'+name).read_text().splitlines()
   proc_udp[name]=[line for line in lines[1:]if len(line.split())>9 and line.split()[9]in inodes]
  worker={}
  if '3162'in owners:
   try:
    task=pathlib.Path('/proc/3162/task/3164')
    stat=task.joinpath('stat').read_text().rsplit(')',1)[1].split()
    if int(stat[19])==2154:
     values=list(map(int,task.joinpath('schedstat').read_text().split()))
     worker={'pid':3162,'tid':3164,'starttime':2154,'state':stat[0],'cpu':int(stat[36]),
             'rt_priority':int(stat[37]),'policy':int(stat[38]),'affinity':sorted(os.sched_getaffinity(3164)),
             'runtime_ns':values[0],'run_delay_ns':values[1],'timeslices':values[2]}
    else:worker={'error':'UPF worker starttime changed; not observing replacement'}
   except (OSError,ValueError,IndexError) as e:worker={'error':str(e)}
  return {'ss':'\n'.join(keep),'owners':owners,'proc_udp':proc_udp,'upf_worker_sched':worker,'exit':p.returncode,'stderr':p.stderr}
 except (OSError,subprocess.TimeoutExpired) as e:return {'error':str(e)}
radio_binding=None
def owned():
 global radio_binding
 try:
  m=json.loads((base/'manifest.json').read_text())
  if m.get('role')!='gnb' or str(base/'run.conf')not in m.get('command',[]):return False
  pid=int((base/'radio.pid').read_text().strip())
  cmd=pathlib.Path('/proc')/str(pid)/'cmdline'
  proc=pathlib.Path('/proc')/str(pid)
  if not(cmd.exists()and str(base/'run.conf').encode() in cmd.read_bytes()):return False
  exe=os.readlink(proc/'exe');cwd=os.readlink(proc/'cwd')
  if exe!='/home/yuzhuo/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/nr-softmodem' or cwd!=str(base):return False
  statparts=(proc/'stat').read_text().rsplit(')',1)[1].split()
  binding=(pid,int(statparts[19]),exe,cwd)
  if radio_binding is None:radio_binding=binding
  return binding==radio_binding
 except (OSError,ValueError):return False
emit({'event':'ready','case':case,'radio_case':radio_case,'unix':time.time(),'affinity':sorted(os.sched_getaffinity(0)),
      'nice':os.getpriority(os.PRIO_PROCESS,0),'start_timeout_s':start_timeout_s,'capture_s':capture_s,'tcp_info_enabled':track_tcp_info,'cc_info_enabled':True,'kernel_release':os.uname().release,'udp':udp_snapshot()})
deadline=time.monotonic()+start_timeout_s
found=False
radio_seen=False
while time.monotonic()<deadline:
 if owned():
  if not radio_seen:
   emit({'event':'radio_seen','unix':time.time(),'udp':udp_snapshot(),'proc_net':snap()})
   radio_seen=True
  out,rc,err=sockets()
  if out:
   found=True;break
 time.sleep(1)
if not found:
 emit({'event':'no_socket_before_deadline','case':case,'unix':time.time()})
else:
 emit({'event':'before','case':case,'unix':time.time(),'proc_net':snap(),'udp':udp_snapshot()})
 start=time.monotonic()
 index=0
 while time.monotonic()-start<capture_s:
  sample_start=time.monotonic();sample_cpu=time.process_time()
  if not owned():
   emit({'event':'radio_ended','unix':time.time(),'elapsed_s':time.monotonic()-start});break
  out,rc,err=sockets()
  udp=udp_snapshot()
  tcp=tcp_info_snapshot(case,out)
  emit({'event':'sample','index':index,'unix':time.time(),'elapsed_s':time.monotonic()-start,'ss':out,'exit':rc,'stderr':err,'udp':udp,
        'tcp_info':tcp,'sample_cost_ms':1000*(time.monotonic()-sample_start),
        'observer_cpu_ms':1000*(time.process_time()-sample_cpu),'observer_total_cpu_ms':1000*time.process_time()})
  index+=1
  # At most1Hz: never catch up with back-to-back samples after a delayed tick.
  delay=min(sample_start+1,start+capture_s)-time.monotonic()
  if delay>0:time.sleep(delay)
 emit({'event':'after','case':case,'unix':time.time(),'proc_net':snap(),'samples':index,'udp':udp_snapshot()})
'''

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case')
    parser.add_argument('--gnb-case', help='Exact restarted gNB session; TCP output remains bound to the measurement case')
    parser.add_argument('--udp', action='store_true', help='Also observe owned GTP-U2152 sockets and recorded corePIDs3162/3157')
    parser.add_argument('--capture-seconds', type=int, default=210, help='Bounded observation duration180..1800 seconds, at most1Hz')
    parser.add_argument('--start-timeout', type=int, default=180, help='Wait30..180 seconds for case socket')
    parser.add_argument('--execute', action='store_true', help='Actually open one read-only gNB SSH observation session; default only prints plan')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z][a-z0-9_]{1,40}', args.case):
        raise SystemExit('Invalid case name')
    if args.gnb_case and not re.fullmatch(r'[a-z][a-z0-9_-]{1,50}', args.gnb_case):
        raise SystemExit('Invalid gNB session name')
    if not 180 <= args.capture_seconds <= 1800 or not 30 <= args.start_timeout <= 180:
        raise SystemExit('Capture must be180..1800 and startup wait30..180 seconds')
    root = Path(__file__).resolve().parent.parent
    output = root / 'private_snapshots' / (args.case + '_tcp_bbr_observer.jsonl')
    tcp_code = Path(__file__).with_name('tcp_info_bbr_readonly.py').read_text(encoding='utf-8')
    code = REMOTE.replace('CASE', repr(args.case), 1).replace('TRACK_UDP', repr(args.udp), 1)
    code = code.replace('RADIO_CASE', repr(args.gnb_case or args.case), 1)
    code = code.replace('CAPTURE_SECONDS', repr(args.capture_seconds), 1).replace('START_TIMEOUT_SECONDS', repr(args.start_timeout), 1).replace('TCP_INFO_CODE', tcp_code, 1)
    compile(code, '<bounded-remote-observer>', 'exec')
    if not args.execute:
        print(json.dumps({'plan_only':True,'case':args.case,'gnb_case':args.gnb_case or args.case,'capture_seconds':args.capture_seconds,'max_frequency_hz':1,'start_timeout':args.start_timeout,'tcp_info':True,'tcp_cc_info':True,'udp':args.udp,'output':str(output),'read_only':True,'host':'gnb','affinity':[0,1],'nice':19,'requires_flag':'--execute'},indent=2))
        return
    if output.exists():
        raise SystemExit('Refusing to replace an existing observation file')
    client = connect('gnb')
    counts = {}
    try:
        command = 'sudo -n taskset -c 0,1 nice -n 19 python3 -u -c ' + shlex.quote(code)
        stdin, stdout, stderr = client.exec_command(command, timeout=args.start_timeout+args.capture_seconds+60)
        stdin.channel.shutdown_write()
        with output.open('x', encoding='utf-8') as f:
            for line in stdout:
                f.write(line)
                f.flush()
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                event = item.get('event', 'unknown')
                counts[event] = counts.get(event, 0) + 1
                if event != 'sample':
                    print(json.dumps({k:v for k,v in item.items() if k not in ['proc_net','udp']}), flush=True)
        err = stderr.read().decode(errors='replace')
        result = {'case': args.case, 'exit': stdout.channel.recv_exit_status(), 'events': counts,
                  'path': str(output), 'stderr': err}
        (root / 'audit_vendor_rf' / (args.case + '-tcp-bbr-observer-status.json')).write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(result), flush=True)
    finally:
        client.close()

if __name__ == '__main__':
    main()
