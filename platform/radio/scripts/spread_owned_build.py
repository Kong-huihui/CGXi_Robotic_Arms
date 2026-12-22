"""Spread only this build's jobs across isolated P cores (no scheduler balancing there)."""
from pathlib import Path
import os,sys,time,subprocess
rootpid=int(sys.argv[1])
cmd=Path(f'/proc/{rootpid}/cmdline').read_bytes()
assert b'cmake' in cmd and b'hardware_migration_20261113/reference-gnb/build-reference' in cmd
cores=[2,4,6,8,10,12,14]
assigned={};counter=0;deadline=time.monotonic()+600
while Path(f'/proc/{rootpid}').exists() and time.monotonic()<deadline:
 rows=subprocess.check_output(['ps','-eo','pid=,ppid=,comm='],text=True).splitlines()
 rows=[(int(a),int(b),c) for a,b,c in (line.split(None,2) for line in rows)]
 owned={rootpid};pending=True
 while pending:
  more={pid for pid,ppid,comm in rows if ppid in owned}
  pending=not more<=owned;owned|=more
 for pid,ppid,comm in rows:
  if pid not in owned or pid==rootpid or comm in ('cmake','ninja'): continue
  if pid not in assigned:
   if ppid in assigned: core=assigned[ppid]
   else: core=cores[counter%len(cores)];counter+=1
   assigned[pid]=core
   try: os.sched_setaffinity(pid,{core})
   except ProcessLookupError: pass
 time.sleep(.15)
print('Finished spreading owned build jobs',len(assigned))
