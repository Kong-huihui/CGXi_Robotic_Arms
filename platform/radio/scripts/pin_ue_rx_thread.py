"""Bounded-run experiment: move the owned UE polling thread off decoder SMT siblings."""
from pathlib import Path
import os,json,sys
r=Path(__file__).resolve().parents[1]
case=sys.argv[1]
assert case.isalnum() and os.geteuid()==0
work=r/'private'/case
pid=int((work/'radio.pid').read_text())
proc=Path('/proc')/str(pid)
exe=(proc/'exe').resolve()
assert str(exe).startswith(str(r)+'/') and exe.name=='nr-uesoftmodem'
threads=[t for t in (proc/'task').iterdir() if (t/'comm').read_text().strip()=='UEthread_0']
assert len(threads)==1
tid=int(threads[0].name)
before=sorted(os.sched_getaffinity(tid))
assert 3 not in before
os.sched_setaffinity(tid,{3})
record={'case':case,'pid':pid,'tid':tid,'before':before,'after':sorted(os.sched_getaffinity(tid)),
 'reason':'CPU3 shares the mostly idle EAL main core2; leaves physical decoder cores unshared by RX busy polling'}
(work/'rx_thread_pin.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps(record))
