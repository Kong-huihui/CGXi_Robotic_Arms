"""Executed on gNB: isolated adapter build, no production writes or RF."""
from pathlib import Path
import difflib,hashlib,json,os,shlex,subprocess
A=Path(__file__).resolve().parent
R=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113');B=R/'ran/build-dpdkrf'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
for p in Path('/proc').glob('[0-9]*/comm'):
    try:assert p.read_text().strip() not in ('nr-softmodem','nr-uesoftmodem')
    except FileNotFoundError:pass
inv=json.loads((A/'build-inventory.json').read_text());src=Path(inv['source']);adapter=B/'liboai_dpdkrfdevif.so'
assert sha(src)==inv['source_sha256'] and sha(adapter)==inv['adapter_sha256']
stage=A/'stage';stage.mkdir(exist_ok=False)
before=src.read_text();after=before.replace('#define DEFAULT_NUM 61440',r'''#include "gnb_rx_scale.h"
static unsigned gnb_rx_shift;
static uint64_t gnb_rx_components,gnb_rx_clipped,gnb_rx_calls;
static void gnb_rx_scale_final(void) {
  fprintf(stderr,"OWN_GNB_RX_SCALE_FINAL shift=%u calls=%lu components=%lu clipped=%lu\n",
          gnb_rx_shift,gnb_rx_calls,gnb_rx_components,gnb_rx_clipped);
}
#define DEFAULT_NUM 61440''',1)
anchor='    if (rr > 0) {\n      static unsigned long rx_calls;'
assert after.count(anchor)==1
after=after.replace(anchor,'''    if (rr > 0) {
      AssertFatal(cc==1 && rr<=nsamps && rr<=DPDKRF_MAX_SAMPLES,"Invalid receive dimensions\\n");
      if(gnb_rx_shift)gnb_rx_clipped+=own_gnb_scale_i16((int16_t*)buff1[0],(size_t)rr*2,gnb_rx_shift);
      gnb_rx_components+=(uint64_t)rr*2;gnb_rx_calls++;
      static unsigned long rx_calls;''',1)
anchor='int device_init(openair0_device_t *device, openair0_config_t *openair0_cfg) {'
assert after.count(anchor)==1
after=after.replace(anchor,anchor+'''
    const char *shift_string=getenv("DPDKRF_GNB_RX_SHIFT");
    char *shift_end=NULL;
    long shift=shift_string?strtol(shift_string,&shift_end,10):0;
    AssertFatal(shift_string && *shift_string && !*shift_end && shift>=0 && shift<=4,
                "Explicit DPDKRF_GNB_RX_SHIFT0..4 required for candidate\\n");
    gnb_rx_shift=(unsigned)shift;
    AssertFatal(atexit(gnb_rx_scale_final)==0,"Cannot register receive scale report\\n");
    fprintf(stderr,"OWN_GNB_RX_SCALE_INIT shift=%u multiplier=%u tx_unchanged=1\\n",gnb_rx_shift,1U<<gnb_rx_shift);
''',1)
candidate=stage/'dpdkrf_oai.c';candidate.write_text(after)
(stage/'gnb_rx_scale.h').write_bytes((A/'gnb_rx_scale.h').read_bytes())
(A/'adapter.patch').write_text(''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile='a/radio/DPDKRF/dpdkrf_oai.c',tofile='b/radio/DPDKRF/dpdkrf_oai.c')))
ca=shlex.split(inv['commands'][0]);assert ca[:2]==['/usr/bin/ccache','/usr/bin/cc'];ca=ca[1:]
original_obj=ca[ca.index('-o')+1]
link=shlex.split(inv['commands'][1]);assert link[:2]==[':','&&'];link=link[2:];link=link[:link.index('&&')]
assert link.count(original_obj)==1 and link[link.index('-o')+1]=='liboai_dpdkrfdevif.so'
protected={str(p):sha(p) for p in (src,adapter,B/original_obj,B/'nr-softmodem',B/'build.ninja',B/'CMakeCache.txt')}
records=[]
def run(name,args):
    argv=['nice','-n','19','taskset','-c','0']+list(map(str,args))
    p=subprocess.run(argv,cwd=B,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
    (A/(name+'.log')).write_bytes(p.stdout)
    assert p.returncode==0,(name,p.returncode,p.stdout.decode(errors='replace')[-2000:])
    records.append({'name':name,'argv':argv,'exit':p.returncode,'log_sha256':sha(A/(name+'.log'))})
baseline_link=link.copy();baseline_link[baseline_link.index('-o')+1]=str(stage/'baseline.so')
run('baseline-link',baseline_link);assert sha(stage/'baseline.so')==inv['adapter_sha256'],'Baseline relink differs'
obj=stage/'dpdkrf_oai.c.o'
for flag,value in [('-c',candidate),('-o',obj),('-MF',str(obj)+'.d'),('-MT',obj)]:ca[ca.index(flag)+1]=str(value)
ca[1:1]=['-iquote',str(src.parent),'-I',str(stage)]
run('candidate-compile',ca)
link[link.index(original_obj)]=str(obj);link[link.index('-o')+1]=str(stage/'liboai_dpdkrfdevif.so')
run('candidate-link',link)
run('selftest-build',['cc','-O2','-Wall','-Werror','-fsanitize=undefined,address','-I',A,A/'scale_selftest.c','-o',stage/'selftest'])
run('selftest',[stage/'selftest'])
assert all(sha(p)==v for p,v in protected.items())
result={'status':'built_offline_not_installed','baseline_relink_exact':True,'protected':protected,'production_unchanged':True,
    'source_sha256':sha(candidate),'header_sha256':sha(stage/'gnb_rx_scale.h'),'adapter_sha256':sha(stage/'liboai_dpdkrfdevif.so'),'stage':str(stage),'commands':records}
(A/'build-result.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ('commands','protected')}))
