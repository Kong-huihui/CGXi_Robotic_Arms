"""Bounded passive workload snapshot before RF; never changes other processes."""
import json,shlex
REMOTE_SNAPSHOT='''import json,pathlib,subprocess,time
out={'wall_ns':time.time_ns(),'loadavg':pathlib.Path('/proc/loadavg').read_text().strip()}
for name,query in [('gpu','--query-gpu=name,utilization.gpu,memory.used'),('compute','--query-compute-apps=pid,process_name,used_memory')]:
 try:
  p=subprocess.run(['nvidia-smi',query,'--format=csv,noheader'],capture_output=True,text=True,timeout=3)
  out[name]={'exit':p.returncode,'rows':p.stdout.strip().splitlines(),'error':p.stderr[:200]}
 except (OSError,subprocess.TimeoutExpired) as e:out[name]={'unavailable':type(e).__name__}
print(json.dumps(out))'''
def collect(run,role):
    r=run(role,'python3 -c '+shlex.quote(REMOTE_SNAPSHOT),10)
    if r.get('exit')!=0:return {'unavailable':'snapshot command failed'}
    try:return json.loads(r['stdout'])
    except (ValueError,KeyError):return {'unavailable':'snapshot result invalid'}
