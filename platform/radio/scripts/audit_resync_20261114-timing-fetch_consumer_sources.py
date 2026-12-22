"""Additional read-only ownership/consumer source receipt; own RF absence guard."""
from pathlib import Path
import base64,hashlib,json,sys
import fetch_sources as fetch
code=fetch.CODE
begin=code.index(" names=['executables/nr-ue.c'")
end=code.index(' total=0',begin)
code=code[:begin]+''' names=[]
 for p in (root/'nfapi').rglob('fapi_nr_ue_interface.h'):
  names.append(str(p.relative_to(root)))
 pattern=re.compile(r'received_config_request|nr_get_carrier_frequencies|nrUE_config|fapi_nr_config_request_t')
 for sub in ['executables','openair1/PHY/INIT','openair1/PHY/NR_UE_TRANSPORT','openair1/SCHED_NR_UE']:
  for path in (root/sub).glob('*'):
   if path.suffix in ['.c','.h'] and pattern.search(path.read_text(errors='replace')):
    names.append(str(path.relative_to(root)))
''' + code[end:]
client=fetch.remote_ops.connect('ue')
try:
 stdin,stdout,stderr=client.exec_command('sudo -n python3 -B -',timeout=90)
 stdin.write('ROOTPATH='+repr(fetch.ROOTS['ue'])+'\nROLE="ue"\nFETCH=True\n'+code)
 stdin.flush();stdin.channel.shutdown_write()
 data=stdout.read();rc=stdout.channel.recv_exit_status()
 assert rc==0,'read_only_fetch_failed'
 d=json.loads(data)
 assert not d['all_radio_processes'] and not d['radio_supervisors'],'RF occupied'
 for name,f in d['files'].items():
  raw=base64.b64decode(f.pop('data'));assert hashlib.sha256(raw).hexdigest()==f['sha256']
  dest=fetch.OUT/'source/ue'/name;dest.parent.mkdir(parents=True,exist_ok=True)
  if dest.exists():assert dest.read_bytes()==raw,'baseline_source_changed'
  else:dest.write_bytes(raw)
 (fetch.OUT/'ue-consumer-source-receipt.json').write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8',newline='\n')
 print(json.dumps({'role':'ue','RF_processes':d['all_radio_processes'],'files':list(d['files']),'read_only':True}))
finally:client.close()
