"""Read retained Nov3 successful run evidence; never touches radio state."""
from pathlib import Path
import base64,json,sys,re,hashlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
code='''from pathlib import Path
import json,base64
r=Path('/home/yuzhuo/fix_oran/evidence_20261103_retry')
files={}
for p in r.iterdir():
 if p.is_file() and p.suffix in ('.txt','.json') and p.stat().st_size<2000000:
  if any(x in p.name for x in ('radio','mac_measurements','source','integrity','RESULT','results','meta')):
   files[p.name]=base64.b64encode(p.read_bytes()).decode()
print(json.dumps({'listing':[(p.name,p.stat().st_size) for p in r.iterdir() if p.is_file()],'files':files}))
'''
encoded=base64.b64encode(code.encode()).decode()
result=run('gnb',"python3 -c 'import base64;exec(base64.b64decode(\""+encoded+"\"))'",30)
assert result['exit']==0,'Historical evidence read failed'
data=json.loads(result['stdout'])
private=Path(__file__).resolve().parents[1]/'private_snapshots/historical-runtime-20261103'
private.mkdir(exist_ok=True)
manifest={}
for name,value in data['files'].items():
 b=base64.b64decode(value);(private/name).write_bytes(b)
 manifest[name]={'bytes':len(b),'sha256':hashlib.sha256(b).hexdigest()}
out={'read_only':True,'source_root':'/home/yuzhuo/fix_oran/evidence_20261103_retry','listing':data['listing'],'files':manifest}
(Path(__file__).parent/'historical_runtime_topology_source_manifest.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
print(json.dumps({'files':manifest,'listing':data['listing']}))
