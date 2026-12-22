"""Extract latest cumulative frame-mod-8/slot counters from one radio log."""
import argparse,json,re
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('log');p.add_argument('--output');a=p.parse_args()
latest={};reports=0
for line in Path(a.log).read_text(errors='replace').splitlines():
 m=re.search(r'PHY_PHASE tag=(\w+) report_frame=(\d+) slot=(\d+)(.*)',line)
 if not m:continue
 reports+=1;tag,frame,slot,tail=m.groups()
 phases={int(phase):{'total':int(total),'failed':int(failed)} for phase,total,failed in re.findall(r'p(\d+)=(\d+)/(\d+)',tail)}
 if len(phases)!=8:continue
 latest[(tag,int(slot))]={'report_frame':int(frame),'phases':phases}
out={'records':reports,'tags':{}}
for (tag,slot),row in sorted(latest.items()):
 total=sum(p['total']for p in row['phases'].values());failed=sum(p['failed']for p in row['phases'].values())
 row.update({'total':total,'failed':failed,'failure_fraction':failed/total if total else None})
 for phase in row['phases'].values():phase['failure_fraction']=phase['failed']/phase['total'] if phase['total'] else None
 out['tags'].setdefault(tag,{})[slot]=row
text=json.dumps(out,indent=2)
if a.output:Path(a.output).write_text(text)
else:print(text)
