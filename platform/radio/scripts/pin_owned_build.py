from pathlib import Path
import os,subprocess
rootpid=591096
cmd=Path(f'/proc/{rootpid}/cmdline').read_bytes()
assert b'hardware_migration_20261113/build-ofed-kernel' in cmd
rows=subprocess.check_output(['ps','-eo','pid=,ppid='],text=True).splitlines()
pairs=[tuple(map(int,x.split())) for x in rows]
owned={rootpid}
while True:
 more={pid for pid,ppid in pairs if ppid in owned}
 if more<=owned:break
 owned|=more
for pid in owned:
 try:os.sched_setaffinity(pid,set(range(8,16)))
 except ProcessLookupError:pass
print('Pinned only this OFED build process tree to CPUs 8-15:',len(owned))
