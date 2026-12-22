"""Authorized RF-off staging only; no build or radio start in this helper."""
from pathlib import Path
import hashlib,io,json,posixpath,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect
G='/home/yuzhuo/fix_oran/hardware_migration_20261113'
U='/home/kong/fix_oran/hardware_migration_20261113'
snapshot=G+'/reference-current-io/ue-current-v1-source-input'
out={'status':'staging','ue_source_files':{}}

def command(client,cmd):
 _,stdout,stderr=client.exec_command(cmd,timeout=20)
 result=stdout.read().decode();error=stderr.read().decode()
 assert stdout.channel.recv_exit_status()==0,error
 return result

c=connect('ue')
try:
 assert not command(c,'pgrep -x nr-uesoftmodem || true').strip(),'UE RF active'
 sf=c.open_sftp();base=U+'/ran/radio/DPDKRF'
 names=sorted(n for n in sf.listdir(base) if n=='dpdkrf_oai.c' or n.endswith('.h'))
 assert 'dpdkrf_oai.c' in names and 'dpdkrf_timestamp.h' in names
 payload={n:sf.file(base+'/'+n,'rb').read() for n in names}
 sf.close()
finally:c.close()
c=connect('gnb')
try:
 assert not command(c,'pgrep -x nr-softmodem || true').strip(),'gNB RF active'
 sf=c.open_sftp()
 parent=G+'/reference-current-io'
 try:sf.stat(parent)
 except FileNotFoundError:sf.mkdir(parent)
 for target in [snapshot,parent+'/gnb-current-v1',parent+'/ue-current-v1']:
  try:sf.stat(target)
  except FileNotFoundError:continue
  raise RuntimeError('Expected fresh path: '+target)
 sf.mkdir(snapshot)
 for name,data in payload.items():
  assert '/' not in name
  sf.putfo(io.BytesIO(data),snapshot+'/'+name)
  with sf.file(snapshot+'/'+name,'rb') as f:assert hashlib.sha256(f.read()).digest()==hashlib.sha256(data).digest()
  out['ue_source_files'][name]=hashlib.sha256(data).hexdigest()
 helper=Path(__file__).resolve().parents[1]/'build_reference_current_io.py'
 data=helper.read_bytes();path=G+'/scripts/build_reference_current_io.py'
 sf.putfo(io.BytesIO(data),path)
 with sf.file(path,'rb') as f:assert f.read()==data
 out.update(status='staged_no_build',snapshot=snapshot,helper_sha256=hashlib.sha256(data).hexdigest())
 sf.close()
finally:c.close()
Path(__file__).with_name('reference_overlay_staging.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
print(json.dumps(out,indent=2))
