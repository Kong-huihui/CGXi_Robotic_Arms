"""Copy selected portable reference artifacts, retaining a build provenance manifest."""
from remote_ops import connect
import io,json,hashlib,posixpath
r='/home/yuzhuo/fix_oran/hardware_migration_20261113'
u='/home/kong/fix_oran/hardware_migration_20261113'
a=connect('gnb');b=connect('ue')
def command(c,cmd):
 _,out,err=c.exec_command(cmd,timeout=60)
 s=out.read().decode();e=err.read().decode();assert out.channel.recv_exit_status()==0,e
 return s
try:
 assert not command(b,'pgrep -x nr-uesoftmodem; true').strip()
 command(b,f'mkdir -p {u}/reference-ue-bin')
 sa=a.open_sftp();sb=b.open_sftp()
 directory=r+'/reference-ue/build-reference'
 command(a,f'git -C {r}/reference-ue add -N radio/DPDKRF/dpdkrf_timestamp.h')
 files=[n for n in sa.listdir(directory) if n=='nr-uesoftmodem' or n.endswith('.so')]
 assert 'nr-uesoftmodem' in files and 'liboai_dpdkrfdevif.so' in files
 manifest={'source_head':command(a,f'git -C {r}/reference-ue rev-parse HEAD').strip(),
  'source_status':command(a,f'git -C {r}/reference-ue status --short'),
  'portable_arch':'haswell; AVX512 off','files':{}}
 patch=command(a,f'git -C {r}/reference-ue diff')
 manifest['source_patch_sha256']=hashlib.sha256(patch.encode()).hexdigest()
 for n in files:
  assert '/' not in n
  with sa.open(directory+'/'+n,'rb') as f: content=f.read()
  sb.putfo(io.BytesIO(content),u+'/reference-ue-bin/'+n)
  sb.chmod(u+'/reference-ue-bin/'+n,0o755)
  manifest['files'][n]=hashlib.sha256(content).hexdigest()
 for sf,path in [(sa,r+'/evidence/reference-ue-source-manifest.json'),(sb,u+'/reference-ue-bin/source_manifest.json')]:
  sf.putfo(io.BytesIO((json.dumps(manifest,indent=2)+'\n').encode()),path)
 sa.putfo(io.BytesIO(patch.encode()),r+'/patches/reference-ue-source.patch')
 print('Deployed reference artifacts',len(files),'source',manifest['source_head'])
finally:a.close();b.close()
