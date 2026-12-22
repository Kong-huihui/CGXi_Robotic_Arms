"""Preconnect, wait for one owned gNB case, then count only its poll TID.

No RF control, sampling, tracepoints, global perf events, or remote file writes.
"""
import argparse
import json
from pathlib import Path
import re
import shlex
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from remote_ops import connect


REMOTE = r'''
import hashlib,json,os,shutil,subprocess,sys,time
from pathlib import Path
session=sys.argv[1];wait_s=int(sys.argv[2]);delay_s=int(sys.argv[3]);seconds=int(sys.argv[4])
assert 1<=wait_s<=180 and 0<=delay_s<=30 and 1<=seconds<=30
root=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113');work=root/'private'/session
os.sched_setscheduler(0,os.SCHED_OTHER,os.sched_param(0));os.nice(19-os.getpriority(os.PRIO_PROCESS,0));os.sched_setaffinity(0,{0,1})
ready={'phase':'ready_wait','session':session,'wall_unix':time.time(),'wait_seconds':wait_s,'delay_seconds':delay_s,'perf_seconds':seconds,'observer_cpus':sorted(os.sched_getaffinity(0)),'observer_nice':os.getpriority(os.PRIO_PROCESS,0)}
print(json.dumps(ready),flush=True)
def identity():
 pid=int((work/'radio.pid').read_text());p=Path('/proc')/str(pid)
 assert (p/'exe').resolve().name=='nr-softmodem' and (p/'cwd').resolve()==work.resolve()
 start=int((p/'stat').read_text().rsplit(')',1)[1].split()[19])
 tids=[int(x.name) for x in (p/'task').iterdir() if (x/'comm').read_text().strip()=='lcore-worker-4']
 assert len(tids)==1
 tid=tids[0];assert os.sched_getaffinity(tid)=={4}
 return pid,tid,start
begin=time.monotonic()
while True:
 try:
  original=identity();break
 except (OSError,ValueError,AssertionError):
  if time.monotonic()-begin>=wait_s:
   print(json.dumps({'phase':'end','reason':'target_wait_timeout'}),flush=True);sys.exit(2)
  time.sleep(.1)
pid,tid,start=original
print(json.dumps({'phase':'target_attached','session':session,'pid':pid,'tid':tid,'wall_unix':time.time()}),flush=True)
time.sleep(delay_s)
assert identity()==original,'Target exited or changed while waiting'
info={'session':session,'pid':pid,'poll_tid':tid,'start_ticks':start,'started_unix':time.time(),'observer':ready,'perf_path':shutil.which('perf')}
lib=root/'driver-source/OAI_IF/libdpdkrf.so';info['driver_sha256']=hashlib.sha256(lib.read_bytes()).hexdigest()
symbols=subprocess.run(['nm','-D','-S','--defined-only',str(lib)],capture_output=True,text=True,check=True)
info['counter_symbols']=[x for x in symbols.stdout.splitlines() if x.split()[-1] in ['lastFrameIdxRx','lastFrameIdxTx','lastSeqRx']]
if not info['perf_path']:
 info['skip_reason']='perf_not_installed'
else:
 v=subprocess.run(['perf','--version'],capture_output=True,text=True);info['perf_version']={'exit':v.returncode,'stdout':v.stdout,'stderr':v.stderr}
 if v.returncode:
  info['skip_reason']='perf_not_usable_no_install_attempted'
 else:
  cmd=['perf','stat','--timeout',str(seconds*1000),'--per-thread','-t',str(tid),'-e','cycles,instructions,cache-references,cache-misses','--no-big-num','-x',','];info['command']=cmd
  print(json.dumps({'phase':'perf_start','session':session,'pid':pid,'tid':tid,'wall_unix':time.time()}),flush=True)
  result=subprocess.run(cmd,capture_output=True,text=True,timeout=seconds+10)
  info['perf_result']={'exit':result.returncode,'stdout':result.stdout,'stderr':result.stderr}
  counts={}
  for line in result.stderr.splitlines():
   f=line.split(',')
   if len(f)>5 and f[1].isdigit() and f[3].startswith('cpu_core/'):
    counts[f[3].split('/')[1]]=int(f[1])
  info['counts']=counts
  if counts.get('cycles'):info['ipc']=counts.get('instructions',0)/counts['cycles']
  if counts.get('cache-references'):info['cache_miss_ratio']=counts.get('cache-misses',0)/counts['cache-references']
info['ended_unix']=time.time();print(json.dumps(info),flush=True)
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('session')
    parser.add_argument('--wait-seconds', type=int, default=180)
    parser.add_argument('--delay-seconds', type=int, default=20)
    parser.add_argument('--seconds', type=int, default=20)
    args = parser.parse_args()
    assert re.fullmatch(r'[A-Za-z0-9_-]+', args.session)
    output = Path(__file__).with_name(args.session + '-poll-perf.jsonl')
    assert not output.exists(), 'Capture already exists'
    client = connect('gnb')
    try:
        client.get_transport().set_keepalive(10)
        argv = ['sudo', '-n', 'python3', '-u', '-', args.session,
                str(args.wait_seconds), str(args.delay_seconds), str(args.seconds)]
        incoming, outgoing, stderr = client.exec_command(' '.join(shlex.quote(x) for x in argv),
                                                         timeout=args.wait_seconds + args.delay_seconds + args.seconds + 30)
        incoming.write(REMOTE)
        incoming.flush()
        incoming.channel.shutdown_write()
        with output.open('x', encoding='utf-8', newline='\n') as stream:
            for line in outgoing:
                stream.write(line)
                stream.flush()
                data = json.loads(line)
                if 'phase' in data:
                    print(json.dumps(data), flush=True)
                else:
                    print(json.dumps({k: data[k] for k in ('session', 'ipc', 'cache_miss_ratio', 'counts', 'skip_reason') if k in data}), flush=True)
        error = stderr.read().decode('utf-8', errors='replace')
        code = outgoing.channel.recv_exit_status()
        if error:
            output.with_suffix('.stderr.txt').write_text(error, encoding='utf-8')
        print(json.dumps({'exit': code, 'output': str(output.resolve())}), flush=True)
        if code:
            raise SystemExit(code)
    finally:
        client.close()


if __name__ == '__main__':
    main()
