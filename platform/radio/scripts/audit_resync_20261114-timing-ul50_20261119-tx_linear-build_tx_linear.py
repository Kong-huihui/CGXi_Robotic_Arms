"""UE-only isolated observer build; no production write and no RF start."""
from pathlib import Path
import difflib,hashlib,json,shlex,subprocess
A=Path(__file__).resolve().parent;R=Path('/home/kong/fix_oran/hardware_migration_20261113');B=R/'ran/build-dpdkrf'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
for p in Path('/proc').glob('[0-9]*/comm'):
    try:assert p.read_text().strip() not in ('nr-softmodem','nr-uesoftmodem')
    except FileNotFoundError:pass
src=R/'ran/radio/DPDKRF/dpdkrf_oai.c';adapter=B/'liboai_dpdkrfdevif.so'
assert sha(src)=='9f89bda3336c02210b2a0b8c89c6ee3ff904f319d49bf9f333df39377ecd99d1'
assert sha(adapter)=='b239afbc8192c616b6a3979ba7a01e32954be051e569be0a8655474f16f7cd2f'
commands=subprocess.check_output(['ninja','-t','commands','liboai_dpdkrfdevif.so'],cwd=B,text=True).splitlines()
compile_lines=[x for x in commands if ' -c '+str(src) in x]
link_lines=[x for x in commands if ' -o liboai_dpdkrfdevif.so ' in x]
assert len(compile_lines)==len(link_lines)==1
ca=shlex.split(compile_lines[0])
if ca[:2]==['/usr/bin/ccache','/usr/bin/cc']:ca=ca[1:]
assert ca[0]=='/usr/bin/cc'
original_obj=ca[ca.index('-o')+1]
link=shlex.split(link_lines[0]);assert link[:2]==[':','&&'];link=link[2:];link=link[:link.index('&&')]
assert link.count(original_obj)==1
protected={str(p):sha(p) for p in (src,adapter,B/original_obj,B/'nr-uesoftmodem',B/'build.ninja',B/'CMakeCache.txt',src.parent/'ue_tx_observer.h')}
stage=A/'stage02';stage.mkdir(exist_ok=False);before=src.read_text();after=before
anchor='int32_t value = (int32_t)source[j] * 16;'
assert after.count(anchor)==1
after=after.replace(anchor,'int32_t value = (int32_t)source[j] * own_tx_factor;',1)
anchor='    const char *observer=getenv("DPDKRF_UE_TX_OBSERVER");'
assert after.count(anchor)==1
after=after.replace(anchor,'    const char *factor=getenv("DPDKRF_UE_TX_LINEAR_FACTOR");\n    AssertFatal(factor && (!strcmp(factor,"4") || !strcmp(factor,"8") || !strcmp(factor,"16")),"Explicit TX factor4/8/16 required\\n");\n    own_tx_factor=atoi(factor);\n'+anchor,1)
anchor='fprintf(stderr,"OWN_UE_TX_OBSERVER_INIT waveform_unchanged=1 sample_rate=122880000 bin_seconds=5\\n");'
assert after.count(anchor)==1
after=after.replace(anchor,'fprintf(stderr,"OWN_UE_TX_OBSERVER_INIT observer_only=1 scale_factor=%d sample_rate=122880000 bin_seconds=5\\n",own_tx_factor);',1)
candidate=stage/'dpdkrf_oai.c';candidate.write_text(after);(stage/'ue_tx_observer.h').write_bytes((A/'ue_tx_observer.h').read_bytes())
(A/'adapter.patch').write_text(''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile='a/radio/DPDKRF/dpdkrf_oai.c',tofile='b/radio/DPDKRF/dpdkrf_oai.c')))
records=[]
def run(name,args):
    argv=['nice','-n','19','taskset','-c','0']+list(map(str,args));p=subprocess.run(argv,cwd=B,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
    (A/(name+'.log')).write_bytes(p.stdout);assert p.returncode==0,(name,p.stdout.decode(errors='replace')[-1800:]);records.append({'name':name,'argv':argv,'exit':0})
baseline=link.copy();baseline[baseline.index(original_obj)]=str(R/'private/ue-tx-observer-20261119/stage/dpdkrf_oai.c.o');baseline[baseline.index('-o')+1]=str(stage/'baseline.so');run('baseline-relink',baseline)
assert sha(stage/'baseline.so')==sha(adapter),'Baseline relink differs'
obj=stage/'dpdkrf_oai.c.o'
for flag,value in [('-c',candidate),('-o',obj),('-MF',str(obj)+'.d'),('-MT',obj)]:ca[ca.index(flag)+1]=str(value)
ca[1:1]=['-iquote',str(src.parent),'-I',str(stage)];run('observer-compile',ca)
link[link.index(original_obj)]=str(obj);link[link.index('-o')+1]=str(stage/'liboai_dpdkrfdevif.so');run('observer-link',link)
assert all(sha(p)==v for p,v in protected.items())
r={'status':'built_offline_not_installed','protected':protected,'production_unchanged':True,'baseline_relink_exact':True,
   'source_sha256':sha(candidate),'header_sha256':sha(stage/'ue_tx_observer.h'),'adapter_sha256':sha(stage/'liboai_dpdkrfdevif.so'),'commands':records}
(A/'build-result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps({k:v for k,v in r.items() if k not in ('commands','protected')}))
