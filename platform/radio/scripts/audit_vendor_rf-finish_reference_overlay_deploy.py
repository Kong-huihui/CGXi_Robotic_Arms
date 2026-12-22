"""Authorized RF-off deployment of the isolated UE loader only; verify hashes."""
from pathlib import Path
import hashlib,io,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect
G='/home/yuzhuo/fix_oran/hardware_migration_20261113'
U='/home/kong/fix_oran/hardware_migration_20261113'
b=Path(__file__).parent
sha=lambda value:hashlib.sha256(value).hexdigest()
c=connect('gnb')
try:
 sf=c.open_sftp();records={}
 for role in ['gnb','ue']:
  output=G+'/reference-current-io/'+role+'-current-v1'
  meta=json.loads(sf.file(output+'/result.json','rb').read())
  assert meta['status']=='built_not_deployed' and meta['protected_reference_hashes_unchanged'] and meta['source_inputs_unchanged']
  assert meta['actual_reference_common_header_in_dependency_file']
  data=sf.file(output+'/loader/liboai_dpdkrfdevif.so','rb').read()
  assert sha(data)==meta['output_sha256']
  assert sf.readlink(output+'/loader/liboai_device.so')=='liboai_dpdkrfdevif.so'
  records[role]=meta
  (b/('reference_overlay_'+role+'_manifest.json')).write_text(json.dumps(meta,indent=2),encoding='utf-8')
  if role=='ue':ue_library=data
 sf.close()
finally:c.close()
c=connect('ue')
try:
 _,out,err=c.exec_command('pgrep -x nr-uesoftmodem || true',timeout=10)
 assert not out.read().strip(),'UE RF active'
 assert out.channel.recv_exit_status()==0,err.read().decode()
 sf=c.open_sftp();protected={}
 for directory in ['reference-ue-bin','ran/build-dpdkrf']:
  for name in sf.listdir(U+'/'+directory):
   if name=='nr-uesoftmodem' or name.endswith('.so') or name=='source_manifest.json':
    path=U+'/'+directory+'/'+name
    protected[path]=sha(sf.file(path,'rb').read())
 source=U+'/ran/radio/DPDKRF'
 for name in sf.listdir(source):
  if name=='dpdkrf_oai.c' or name.endswith('.h'):protected[source+'/'+name]=sha(sf.file(source+'/'+name,'rb').read())
 parent=U+'/reference-current-io'
 try:sf.stat(parent)
 except FileNotFoundError:sf.mkdir(parent)
 output=parent+'/ue-current-v1'
 try:sf.stat(output)
 except FileNotFoundError:pass
 else:raise RuntimeError('UE overlay directory already exists; refuse overwrite')
 sf.mkdir(output);sf.mkdir(output+'/loader')
 path=output+'/loader/liboai_dpdkrfdevif.so'
 sf.putfo(io.BytesIO(ue_library),path);sf.chmod(path,0o755)
 sf.symlink('liboai_dpdkrfdevif.so',output+'/loader/liboai_device.so')
 actual=sha(sf.file(path,'rb').read())
 assert actual==records['ue']['output_sha256']
 assert sf.readlink(output+'/loader/liboai_device.so')=='liboai_dpdkrfdevif.so'
 after={path:sha(sf.file(path,'rb').read()) for path in protected}
 assert after==protected,'Protected own/reference UE artifacts changed'
 result={'status':'both_overlays_ready_no_rf_started',
         'gnb_loader':G+'/reference-current-io/gnb-current-v1/loader',
         'gnb_sha256':records['gnb']['output_sha256'],
         'ue_loader':output+'/loader','ue_sha256':actual,
         'ue_protected_original_hashes':protected,'ue_protected_originals_unchanged':True,
         'both_reference_build_originals_unchanged':True,
         'abi_values':records['ue']['abi_values']}
 sf.close()
finally:c.close()
(b/'reference_overlay_deployment_result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in result.items() if k!='ue_protected_original_hashes'},indent=2))
