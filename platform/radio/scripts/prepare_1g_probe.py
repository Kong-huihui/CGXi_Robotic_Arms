"""Reserve two 1GB pages at runtime and mount a dedicated diagnostic pool."""
from pathlib import Path
import os,subprocess,json
assert os.geteuid()==0
r=Path(__file__).resolve().parents[1]
nr=Path('/sys/kernel/mm/hugepages/hugepages-1048576kB/nr_hugepages')
before=int(nr.read_text())
assert before==0,'Existing 1GB pool requires investigation before changing'
nr.write_text('2\n')
after=int(nr.read_text())
record={'before':before,'after':after,'runtime_only':True}
if after==2:
 dest=r/'private/huge-1g';dest.mkdir(mode=0o700,exist_ok=True)
 subprocess.run(['mount','-t','hugetlbfs','-o','pagesize=1G,mode=0700','none',str(dest)],check=True)
 record['mount']=str(dest)
(r/'evidence/huge-1g-probe.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps(record))
