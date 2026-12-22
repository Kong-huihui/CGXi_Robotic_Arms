"""Parent-authorized RF-off gNB deployment; never starts RF or touches UE."""
from pathlib import Path
import hashlib,json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import remote_ops

BASE=Path(__file__).resolve().parent
ROOT='/home/yuzhuo/fix_oran/hardware_migration_20261113'
remote=ROOT+'/control/mbuf_reuse_assets_'+str(time.time_ns())
files=['apply_reuse_candidate.py','prototype-dpdkrf_lib.c','vendor_rf_rx_mbuf_reuse.h','current_source/manifest.json']
record={'role':'gnb','authorized_by':'root RF-off exclusive maintenance after ref152/checkpoint8847',
        'assets_directory':remote,'RF_started':False,'assets':{}}
c=remote_ops.connect('gnb')
try:
 sf=c.open_sftp()
 try:sf.stat(ROOT+'/control')
 except FileNotFoundError:sf.mkdir(ROOT+'/control')
 sf.mkdir(remote);sf.mkdir(remote+'/current_source')
 for rel in files:
  data=(BASE/rel).read_bytes()
  with sf.open(remote+'/'+rel,'wb') as f:f.write(data)
  sf.chmod(remote+'/'+rel,0o644)
  with sf.open(remote+'/'+rel,'rb') as f:actual=f.read()
  assert actual==data,rel
  record['assets'][rel]=hashlib.sha256(data).hexdigest()
 sf.close()
 helper=remote+'/apply_reuse_candidate.py'
 for name,args in [('inspect',''),('execute',' --execute')]:
  _,out,err=c.exec_command('sudo -n python3 '+helper+args,timeout=180)
  output=out.read().decode(errors='replace');errors=err.read().decode(errors='replace');code=out.channel.recv_exit_status()
  result={'exit':code,'stderr':errors}
  try:result['result']=json.loads(output)
  except json.JSONDecodeError:result['stdout']=output
  record[name]=result
  (BASE/'deployment-result.json').write_text(json.dumps(record,indent=2)+'\n')
  print(json.dumps({'phase':name,'exit':code,'status':result.get('result',{}).get('status'),'stderr':errors},indent=2),flush=True)
  if code:raise RuntimeError(name+' failed; review deployment-result.json and remote backupmanifest')
 state=record['execute']['result'];assert state['status']=='applied_default_off'
 op=state['operation']
 # Retrieve authoritative operation manifest and build log through sudo stdout;
 # the operation backup is intentionally private, with no new read permission.
 for filename in ['manifest.json','build.log']:
  _,out,err=c.exec_command('sudo -n cat '+op+'/'+filename,timeout=20)
  data=out.read();errors=err.read().decode();code=out.channel.recv_exit_status()
  assert code==0,(filename,errors)
  (BASE/('deployed-'+filename)).write_bytes(data)
 print(json.dumps({'status':state['status'],'operation':op,'assets':remote,
                   'binary_before':state['before'][ROOT+'/driver-source/OAI_IF/libdpdkrf.so']['sha256'],
                   'binary_after':state['candidate_lib_sha256'],
                   'protected_unchanged':state['protected_before']==state['protected_after_build'],
                   'RF_started':False},indent=2))
finally:c.close()
