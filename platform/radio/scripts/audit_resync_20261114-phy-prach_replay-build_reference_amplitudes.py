"""Execute existing standalone generator only; all artifacts in idle scratch."""
import hashlib,json,shlex,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect
old=json.loads((HERE/'build-receipt.json').read_text(encoding='utf-8'))
c=connect('vendor_gnb');runs=[]
def run(cmd):
 _,o,e=c.exec_command(cmd,timeout=90);a=o.read().decode();b=e.read().decode();return o.channel.recv_exit_status(),a,b
try:
 for amp in [32,64,128]:
  target=old['stage']+'/bounded-amp'+str(amp)
  rc,a,b=run('mkdir -p '+shlex.quote(target));assert rc==0,b
  rc,a,b=run(shlex.join(['nice','-n','15','taskset','-c','2,3',old['stage']+'/prach-generator',old['headers_stage']+'/libdfts-own.so',target,str(amp),'273'])+' 2>'+shlex.quote(target+'/generator.log'));assert rc==0,b
  meta=[json.loads(s) for s in a.splitlines() if s.startswith('{')];assert len(meta)==64
  local=HERE/'private/templates'/('amp'+str(amp));local.mkdir(parents=True,exist_ok=True)
  with c.open_sftp() as sf:
   for row in meta:
    p=local/('preamble-%02d.iq16'%row['preamble']);sf.get(target+'/'+p.name,str(p));row['sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
  (local/'manifest.json').write_text(json.dumps(meta,indent=2)+'\n',encoding='utf-8')
  runs.append({'amp':amp,'templates':len(meta),'maximum_component_peak':max(x['peak'] for x in meta)})
 proof={'existing_generator_binary_sha256':'a6fef0a66b064337e8eb6b7bc5ebec4918c0d91c5330a9bb077d5b8aafdf4c43','RF':False,'production_modified':False,'runs':runs}
 (HERE/'bounded-amplitude-generation.json').write_text(json.dumps(proof,indent=2)+'\n',encoding='utf-8');print(json.dumps(proof))
finally:c.close()
