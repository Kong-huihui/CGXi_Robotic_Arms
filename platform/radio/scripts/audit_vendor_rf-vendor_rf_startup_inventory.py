"""Read-only supplier RF startup files and old radio log inventory."""
from pathlib import Path
import argparse,base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
p=argparse.ArgumentParser();p.add_argument('role',choices=['vendor_gnb','vendor_ue']);a=p.parse_args()
script=r'''
import json,pathlib,re
out={'logs':[],'scripts':{}}
for root in ['/home/oi/log','/home/oi/logs']:
 p=pathlib.Path(root)
 if p.is_dir():
  for f in sorted(p.iterdir()):
   if f.is_file():out['logs'].append({'path':str(f),'bytes':f.stat().st_size,'mtime':f.stat().st_mtime})
for name in ['/home/oi/nic40g.sh','/home/oi/init_dpdk.sh','/home/oi/NB_UE_CMD.txt','/home/oi/lfq/NB_UE_CMD.txt']:
 p=pathlib.Path(name)
 if p.is_file() and p.stat().st_size<100000:
  lines=[]
  for line in p.read_text(errors='replace').splitlines():
   if re.search(r'pass|token|secret|sudo\s+-S|echo.*\|.*sudo',line,re.I):line='[redacted potentially credential-bearing line]'
   lines.append(line)
  out['scripts'][name]='\n'.join(lines)
print(json.dumps(out))
'''
encoded=base64.b64encode(script.encode()).decode()
r=run(a.role,"sudo -n python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",timeout=30)
assert r.get('exit')==0,r
d=json.loads(r['stdout']);Path(__file__).with_name(a.role+'_rf_startup_inventory.json').write_text(json.dumps(d,indent=2),encoding='utf-8')
print(json.dumps(d,indent=2))
