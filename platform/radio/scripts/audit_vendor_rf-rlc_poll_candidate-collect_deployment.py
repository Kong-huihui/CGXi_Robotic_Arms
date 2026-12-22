"""Read-only collection of completed build state and its three build logs."""
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect
B=Path(__file__).parent
remote='/home/yuzhuo/fix_oran/hardware_migration_20261113/candidates/rlc-poll-highest-v2-initial'
c=connect('gnb')
try:
 s=c.open_sftp();dest=B/'deployment';dest.mkdir(exist_ok=True)
 hashes={}
 for name in ['state.json','build-0.log','build-1.log','build-2.log']:
  with s.open(remote+'/'+name,'rb') as f:data=f.read()
  (dest/name).write_bytes(data);hashes[name]=hashlib.sha256(data).hexdigest()
 s.close()
 state=json.loads((dest/'state.json').read_text())
 assert state['phase']=='complete'
 summary={'phase':state['phase'],'stage':state['stage'],'main_sha256':state['main_sha256'],
          'source_sha256':state['source_sha256'],'protected_files':len(state['protected']),
          'backed_up_files':len(state['backup']),'collected_sha256':hashes,
          'default_enabled':False,'rf_started_by_this_agent':False,'source_modified_only':'nr_rlc_entity_am.c'}
 (dest/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
 print(json.dumps(summary))
finally:c.close()
