"""One authorized RF-off isolated build. No production installation or RF."""
from pathlib import Path
import datetime,hashlib,json,shlex,sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT));import remote_ops
R='/home/kong/fix_oran/hardware_migration_20261113'
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
 c=remote_ops.connect('ue');receipt={'production_install':False,'RF_started':False,'steps':[]}
 try:
  tag=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S');dest=R+'/private/reestab-xer-assets-'+tag
  user=remote_ops.credentials()['ue'][0]
  def cmd(command,timeout=180):
   _,out,err=c.exec_command(command,timeout=timeout);s=out.read().decode();e=err.read().decode();code=out.channel.recv_exit_status()
   receipt['steps'].append({'command':command,'exit':code,'stdout':s,'stderr':e})
   if code:raise RuntimeError('Remote isolated build step failed: '+str(code)+' '+e[-1500:])
   return s
  cmd('sudo -n mkdir -m 700 '+shlex.quote(dest)+' && sudo -n chown '+shlex.quote(user)+':'+shlex.quote(user)+' '+shlex.quote(dest))
  sf=c.open_sftp();assets={}
  for name in ('build_reestab_xer_isolated.py','rrc-build-readonly-inventory-complete.json'):
   raw=(HERE/name).read_bytes();assert b'\r' not in raw
   path=dest+'/'+name
   with sf.file(path,'wb') as f:f.write(raw)
   sf.chmod(path,0o600);assets[path]=sha(raw)
  sf.close();receipt['assets']=assets
  checks='import hashlib,json;from pathlib import Path;d='+repr(assets)+';assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in d.items());print(json.dumps(d))'
  cmd('sudo -n python3 -c '+shlex.quote(checks))
  base='sudo -n python3 '+shlex.quote(dest+'/build_reestab_xer_isolated.py')+' --inventory '+shlex.quote(dest+'/rrc-build-readonly-inventory-complete.json')+' --inventory-sha '+assets[dest+'/rrc-build-readonly-inventory-complete.json']
  receipt['inspection']=json.loads(cmd(base))
  receipt['build']=json.loads(cmd(base+' --build'))
  op=receipt['build']['operation'];sf=c.open_sftp()
  for name in ('built-manifest.json','baseline-xer-disassembly.txt','candidate-xer-disassembly.txt'):
   raw=cmd('sudo -n cat '+shlex.quote(op+'/'+name)).encode()
   (HERE/name).write_bytes(raw)
  sf.close();receipt['status']='isolated_build_complete_no_install'
 finally:
  c.close();(HERE/'build-execution.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({'status':receipt.get('status','failed'),'build':receipt.get('build')},ensure_ascii=False))
if __name__=='__main__':main()
