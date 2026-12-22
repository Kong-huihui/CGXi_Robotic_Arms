"""Actual version-specific adapters/DSOs with all LLR input pages read-only.
Private supplier scratch only. This is not a production capture or timing test.
"""
from pathlib import Path
import hashlib,json,shlex,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
from remote_ops import connect
build=json.loads((HERE/'scratch-build.json').read_text());scratch=build['scratch']
source=(HERE/'decoder_adapter.c').read_text();source=source.replace('#include <dlfcn.h>','#include <dlfcn.h>\n#include <sys/mman.h>\n#include <unistd.h>')
old='int16_t *llr=zeros(2*G);';assert source.count(old)==1
source=source.replace(old,'size_t page_size=sysconf(_SC_PAGESIZE); size_t llr_pages=((2*G+64+page_size-1)/page_size)*page_size; int16_t *llr=mmap(NULL,llr_pages,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0); if(llr==MAP_FAILED)fail("input mmap failed");')
old='uint64_t began=mono_ns();int result=decode(&slot);';assert source.count(old)==1
source=source.replace(old,'if(mprotect(llr,llr_pages,PROT_READ))fail("input mprotect failed");\n  uint64_t began=mono_ns();int result=decode(&slot);')
assert source.count('free(llr);')==1
source=source.replace('free(llr);','munmap(llr,llr_pages);')
p=HERE/'private/readonly_decoder_adapter.c';p.parent.mkdir(exist_ok=True);p.write_text(source,encoding='utf-8',newline='\n')
c=connect('vendor_gnb')
try:
 with c.open_sftp() as s:s.put(str(p),scratch+'/readonly_decoder_adapter.c')
 code=r'''
import json,os,pathlib,resource,subprocess,hashlib,random,array
s=pathlib.Path(SCRATCH);build=BUILD;result={'builds':[],'runs':[]}
def nocore():resource.setrlimit(resource.RLIMIT_CORE,(0,0))
def run(cmd):
 p=subprocess.run(['nice','-n','19','taskset','-c','2',*cmd],text=True,capture_output=True,timeout=60,preexec_fn=nocore)
 return dict(exit=p.returncode,stdout=p.stdout,stderr=p.stderr)
libs={n:next((s/(n+'_snapshot/ran')).rglob('libldpc.so')) for n in ['own','vendor']}
for n in ['own','vendor']:
 cmd=next(x['command'] for x in build['builds'] if x['name']==n).copy();cmd[cmd.index(str(s/'decoder_adapter.c'))]=str(s/'readonly_decoder_adapter.c');cmd[-1]=str(s/('readonly-adapter-'+n))
 r=run(cmd);r.update(name=n,command=cmd);result['builds'].append(r);assert r['exit']==0,r
for mcs in [19,20,21]:
 prefix=s/('nonzero-own-'+str(mcs));rng=random.Random(20261114+mcs)
 random_llr=s/('readonly-random-'+str(mcs)+'.llr16');random_llr.write_bytes(array.array('h',[rng.randrange(-127,128) for _ in range(235872)]).tobytes())
 zero_llr=s/('readonly-zero-'+str(mcs)+'.llr16');zero_llr.write_bytes(bytes(235872*2))
 for kind,payload in [('ideal',pathlib.Path(str(prefix)+'.llr16')),('random',random_llr),('zero',zero_llr)]:
  for n in ['own','vendor']:
   for mode in ['shared','independent']:
    r=run([str(s/('readonly-adapter-'+n)),str(libs[n]),str(prefix)+'.txt',str(payload),mode]);lines=[l for l in r['stdout'].splitlines() if l.startswith('{')]
    d=json.loads(lines[-1]) if len(lines)==1 else None
    okay=r['exit']==0 and d and d['input_unchanged'] and (d['accepted'] if kind=='ideal' else not d['accepted'])
    result['runs'].append(dict(mcs=mcs,input=kind,decoder=n,mode=mode,passed=bool(okay),exit=r['exit'],result={k:d.get(k) for k in ['decoder_return','input_unchanged','accepted','tb_crc_ok','zero_pdu_rejected','processed_segments','input_sha256','output_sha256']} if d else None,stderr=r['stderr']))
result['all_passed']=len(result['runs'])==36 and all(r['passed'] for r in result['runs'])
result['library_sha256']={n:hashlib.sha256(p.read_bytes()).hexdigest() for n,p in libs.items()}
print(json.dumps(result))
'''.replace('SCRATCH',repr(scratch)).replace('BUILD',repr(build))
 _,o,e=c.exec_command(shlex.join(['python3','-c',code]),timeout=120);out=o.read().decode();err=e.read().decode();rc=o.channel.recv_exit_status();assert rc==0,(rc,err)
 result=json.loads(out);result.update(source_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),scope='Actual libraries under first-RV0 serial replay with input pages PROT_READ; ideal/random/zero inputs. No RF/current PDSCH or timing claim.',RF=False,ownUE_connected=False,production_modified=False)
 (HERE/'readonly-input-results.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({'all_passed':result['all_passed'],'cases':len(result['runs']),'library_sha256':result['library_sha256']}))
finally:c.close()
