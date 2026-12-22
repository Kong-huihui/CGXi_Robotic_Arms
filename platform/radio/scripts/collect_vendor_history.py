from remote_ops import connect,run
from pathlib import Path
import json,collections
for role in ['vendor_gnb','vendor_ue']:
 c=connect(role)
 try:
  with c.open_sftp() as s:s.put('vendor_history_audit.py','/tmp/oran_vendor_history_audit.py')
 finally:c.close()
 r=run(role,'sudo -n python3 /tmp/oran_vendor_history_audit.py',30)
 assert r.get('exit')==0,r
 data=json.loads(r['stdout'])
 Path('evidence/'+role+'-history-allowlist.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
 groups={}
 for x in data['history_commands']:
  if x['kind']=='radio' and not (x.get('-r')=='273' or '273PRB.dpdk' in x.get('-O','')):continue
  fields={k:v for k,v in x.items() if k not in ['line','timestamp_if_recorded','inferred_cwd','cwd_warning']}
  key=json.dumps(fields,sort_keys=True)
  groups.setdefault(key,dict(fields,lines=[]))['lines'].append(x['line'])
 print(role,json.dumps(list(groups.values())[-25:],ensure_ascii=False))
