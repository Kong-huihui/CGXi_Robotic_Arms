"""Parent explicitly authorized this bounded RF-off update on both owned hosts."""
import concurrent.futures,json,shlex,sys,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect,credentials
here=Path(__file__).resolve().parent
def deploy(role):
 client=connect(role)
 try:
  package='/tmp/harq-stride31-'+uuid.uuid4().hex;sftp=client.open_sftp();sftp.mkdir(package,0o700)
  for name in ('deploy_stride_remote.py','harq-stride31-header.patch','nr_harq_link_diag.h'):sftp.put(str(here/name),package+'/'+name)
  cmd='sudo -S -p '+shlex.quote('')+' python3 '+shlex.quote(package+'/deploy_stride_remote.py')+' '+role+' '+shlex.quote(package)
  stdin,stdout,stderr=client.exec_command(cmd,timeout=1300)
  stdin.write(credentials()[role][2]+'\n');stdin.flush();stdin.channel.shutdown_write()
  output=stdout.read().decode();error=stderr.read().decode();code=stdout.channel.recv_exit_status()
  record={'role':role,'exit':code,'stderr':error}
  try:record['result']=json.loads(output)
  except ValueError:record['stdout']=output
  (here/('deployment-'+role+'.json')).write_text(json.dumps(record,indent=2),encoding='utf-8')
  r=record.get('result',{})
  print(json.dumps({'role':role,'exit':code,'phase':r.get('phase'),'backup':r.get('backup'),'changed_outputs':r.get('changed_outputs'),'error':error[-1500:]}),flush=True)
 finally:client.close()
if __name__=='__main__':
 with concurrent.futures.ThreadPoolExecutor(max_workers=2)as pool:list(pool.map(deploy,('gnb','ue')))
