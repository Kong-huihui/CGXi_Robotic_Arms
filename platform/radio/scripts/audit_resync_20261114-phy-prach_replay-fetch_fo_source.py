"""Read-only own-gNB source retrieval; no ownUE connection or mutation."""
import hashlib,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect
base='/home/yuzhuo/fix_oran/hardware_migration_20261113/ran/'
rel='openair1/PHY/TOOLS/get_sin_cos.c'
c=connect('gnb')
try:
 _,o,e=c.exec_command('sudo -n cat '+base+rel,timeout=20);data=o.read();error=e.read();assert o.channel.recv_exit_status()==0,error
 target=HERE/'private/source'/rel;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
 proof={'role':'gnb','path':rel,'sha256':hashlib.sha256(data).hexdigest(),'read_only':True,'own_UE_connected':False}
 # Find exact source hash in the already obtained UE protection inventory.
 doc=json.loads((ROOT/'audit_resync_20261114/timing/guarded-inspect-result.json').read_text(encoding='utf-8'))
 hits=[]
 def walk(v,path=''):
  if isinstance(v,dict):
   for k,x in v.items():
    if 'get_sin_cos.c' in str(k):hits.append({'json_path':path+'/'+str(k),'value':x})
    walk(x,path+'/'+str(k))
  elif isinstance(v,list):
   for i,x in enumerate(v):walk(x,path+'/'+str(i))
 walk(doc);proof['UE_cached_inventory_hits']=hits
 (HERE/'fo-source-proof.json').write_text(json.dumps(proof,indent=2)+'\n',encoding='utf-8');print(json.dumps(proof,indent=2))
finally:c.close()
