"""Read-only library/header evidence for an isolated ideal-LLR test plan."""
import hashlib,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import remote_ops
out=Path(__file__).resolve().parent
private=out.parents[1]/'private_snapshots'/'coding_kernel_libraries'
private.mkdir(parents=True,exist_ok=True)
root='/home/yuzhuo/fix_oran/hardware_migration_20261113/ran'
paths=['openair1/PHY/CODING/nrLDPC_decoder/nrLDPC_types.h',
       'openair1/PHY/CODING/nrLDPC_decoder/nrLDPCdecoder_defs.h',
       'common/utils/LOG/log.h','common/utils/T/T.h','build-dpdkrf/libldpc.so']
c=remote_ops.connect('gnb')
try:
 s=c.open_sftp();result={}
 for rel in paths:
  with s.file(root+'/'+rel,'rb') as f:data=f.read()
  target=private/'gnb-libldpc.so' if rel.endswith('.so') else out/'gnb'/rel
  target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
  result[rel]={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'local':str(target)}
 s.close()
finally:c.close()
(out/'kernel-artifact-manifest.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({'files':len(result),'lib_sha256':result['build-dpdkrf/libldpc.so']['sha256']}))
