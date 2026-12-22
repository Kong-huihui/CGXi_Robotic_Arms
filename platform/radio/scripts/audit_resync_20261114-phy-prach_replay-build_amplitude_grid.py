"""Exact-generator amplitude sweep on idle vendor scratch. No RF or EAL."""
import hashlib,json,shlex,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect

old=json.loads((HERE/'build-receipt.json').read_text(encoding='utf-8'))
text=(HERE/'private/replay/prach_generator.c').read_text(encoding='utf-8')
prefix,main=text.split('int main(int argc,char **argv)',1)
main='int main(int argc,char **argv)'+main
main=main.replace('if(argc!=5)', 'if(argc!=3)').replace('const int amp=atoi(argv[3]),prbs=atoi(argv[4]);if(amp< -32768||amp>32767||(prbs!=217&&prbs!=273))return 65;', 'const int prbs=273; int amp=0;')
begin=main.index(' for(int pre=0;pre<64;pre++){')
end=main.index(' free(data);',begin)
main=main[:begin]+r'''
 const int pres[]={32,12,62,61,11,49,17,38,56,25,13,33,45,34,8};
 FILE*f=fopen(argv[2],"wb");if(!f)return 69;
 for(amp=-128;amp<=32;amp++)for(unsigned ix=0;ix<sizeof(pres)/sizeof(pres[0]);ix++){
  memset(data,0,61440*sizeof(*data));p->ra_PreambleIndex=pres[ix];p->prach_tx_power=amp;
  generate_nr_prach(ue,0,1,19,tx);
  if(fwrite(data+1216,sizeof(*data),4096,f)!=4096)return 70;
 }
 fclose(f);
 printf("{\"amp_min\":-128,\"amp_max\":32,\"pres\":[32,12,62,61,11,49,17,38,56,25,13,33,45,34,8],\"period_samples\":4096,\"format\":\"int16_le_iq\",\"order\":\"amp,preamble,sample,IQ\"}\n");
'''+main[end:]
source=prefix+main
assert 'argv[3]' not in source and 'argv[4]' not in source
path=HERE/'private/replay/prach_amplitude_grid.c';path.write_text(source,encoding='utf-8',newline='\n')
c=connect('vendor_gnb')
def run(cmd,timeout=90):
 _,o,e=c.exec_command(cmd,timeout=timeout);a=o.read().decode();b=e.read().decode();return {'exit':o.channel.recv_exit_status(),'stdout':a,'stderr':b}
try:
 r=run('mktemp -d /tmp/oran-prach-amp.XXXXXX');assert r['exit']==0
 stage=r['stdout'].strip();assert stage.startswith('/tmp/oran-prach-amp.')
 with c.open_sftp() as sf:sf.put(str(path),stage+'/prach_amplitude_grid.c')
 cmd=[v.replace(old['stage']+'/prach_generator.c',stage+'/prach_amplitude_grid.c').replace(old['stage']+'/prach-generator',stage+'/prach-amplitude-grid') for v in old['command']]
 build=run(shlex.join(cmd));assert build['exit']==0,build
 target=stage+'/grid.iq16'
 result=run(shlex.join(['nice','-n','15','taskset','-c','2,3',stage+'/prach-amplitude-grid',old['headers_stage']+'/libdfts-own.so',target])+' 2>'+shlex.quote(stage+'/generator.log'))
 assert result['exit']==0,result
 meta=json.loads(result['stdout'].splitlines()[-1])
 local=HERE/'private/amplitude-grid.iq16'
 with c.open_sftp() as sf:sf.get(target,str(local))
 assert local.stat().st_size==161*15*4096*4
 meta.update({'RF':False,'EAL':False,'production_modified':False,'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'grid_sha256':hashlib.sha256(local.read_bytes()).hexdigest(),'stage':stage,'build':build,'command':cmd,'actual_DFT_sha256':'9b93909586b77b2be05c1e75770fe36271c76acc8c43dfe15d986919501f338b'})
 meta['hash_receipt']=run('sha256sum '+shlex.quote(stage+'/prach-amplitude-grid')+' '+shlex.quote(old['headers_stage']+'/libdfts-own.so'))
 (HERE/'amplitude-grid-receipt.json').write_text(json.dumps(meta,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({k:meta[k] for k in ['stage','grid_sha256','source_sha256','RF','EAL','production_modified']}))
finally:c.close()
