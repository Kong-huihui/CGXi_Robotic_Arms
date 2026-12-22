"""Read-only bounded source reference index. Refuses every active radio/supervisor."""
from pathlib import Path
import json
import fetch_sources as fetch

base = fetch.CODE[:fetch.CODE.index('def git(')]
code = base + r'''
assert not radios and not supervisors, 'RF_or_supervisor_present'
patterns = ['ssb_beam_id_list', 'max_tdd_periodicity_list', 'num_prach_fd_occasions_list',
            'unused_root_sequences_list', 'received_config_request', 'nr_ue_send_synch_request(',
            'NR_MAC_RA_START_REESTABLISHMENT']
hits=[]
for sub in ['executables', 'openair1', 'openair2']:
 for p in (root/sub).rglob('*'):
  if p.suffix not in ['.c','.h','.cpp']: continue
  if any(x in ['build','asn1c'] for x in p.parts): continue
  text=p.read_text(errors='replace')
  for n,line in enumerate(text.splitlines(),1):
   if any(x in line for x in patterns):
    hits.append({'path':str(p.relative_to(root)), 'line':n, 'text':line.strip()})
assert len(hits)<4000
print(json.dumps({'read_only':True,'unix':time.time(),'RF_processes':radios,
 'radio_supervisors':supervisors,'patterns':patterns,'hits':hits}),flush=True)
'''
client=fetch.remote_ops.connect('ue')
try:
 stdin,stdout,stderr=client.exec_command('sudo -n python3 -B -',timeout=90)
 stdin.write('ROOTPATH='+repr(fetch.ROOTS['ue'])+'\n'+code)
 stdin.flush();stdin.channel.shutdown_write()
 raw=stdout.read();rc=stdout.channel.recv_exit_status()
 assert rc==0,'readonly_source_index_failed'
 d=json.loads(raw)
 (fetch.OUT/'ue-ownership-reference-index.json').write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8',newline='\n')
 print(json.dumps({'read_only':True,'hits':len(d['hits']),'RF_processes':d['RF_processes']}))
finally:client.close()
