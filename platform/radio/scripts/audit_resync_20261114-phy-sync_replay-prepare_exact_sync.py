"""Build an offline exact-function PSS/SSS replay source using captured real OAI headers."""
from pathlib import Path
import hashlib,json,re,shutil
R=Path(__file__).resolve().parent;H=R/'private/headers';U=R/'ue-source';OUT=R/'private/replay';OUT.mkdir(exist_ok=True)
def func(text,name):
 m=re.search(r'(?m)^(?:static )?(?:inline )?[A-Za-z_][\w\s\*]*\b'+re.escape(name)+r'\s*\(',text);assert m,name
 a=text.index('{',m.end());i=a;depth=0;quote=None;line=False;block=False
 while i<len(text):
  c=text[i];n=text[i+1:i+2]
  if line:
   if c=='\n':line=False
  elif block:
   if c=='*' and n=='/':block=False;i+=1
  elif quote:
   if c=='\\':i+=1
   elif c==quote:quote=None
  elif c=='/' and n=='/':line=True;i+=1
  elif c=='/' and n=='*':block=True;i+=1
  elif c in ('\"',"'"):quote=c
  elif c=='{':depth+=1
  elif c=='}':
   depth-=1
   if depth==0:return text[m.start():i+1]
  i+=1
 raise ValueError(name)
items=[(U/'openair1/PHY/NR_UE_TRANSPORT/pss_nr.c',['generate_pss_nr','generate_pss_nr_time','pss_search_time_nr']),
(U/'openair1/PHY/NR_UE_TRANSPORT/sss_nr.c',['init_context_sss_nr','pss_ch_est_nr','pss_sss_extract_nr','rx_sss_nr']),
(H/'openair1/PHY/MODULATION/nr_modulation.c',['perform_symbol_rotation','init_timeshift_rotation']),
(H/'openair1/PHY/MODULATION/slot_fep_nr.c',['apply_nr_rotation_symbol_RX']),
(U/'openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c',['compensate_freq_offset','generate_table','do_time_to_freq','nr_search_ssb_common'])]
blocks=[];proof=[]
for path,names in items:
 text=path.read_text(encoding='utf-8')
 for name in names:
  block=func(text,name);blocks.append(block);proof.append({'function':name,'source':str(path.relative_to(R)),'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'exact_function_text_sha256':hashlib.sha256(block.encode()).hexdigest()})
# Restore actual UE AMP header, whose hash differs from gNB solely/explicitly by owned UE changes.
impl=Path('audit_resync_20261114/phy/llr_replay/own_snapshot/ran/openair1/PHY/impl_defs_top.h');guard=json.loads(Path('audit_resync_20261114/timing/deployed-manifest.json').read_text())['source_hashes']
assert hashlib.sha256(impl.read_bytes()).hexdigest()==guard['openair1/PHY/impl_defs_top.h'];shutil.copyfile(impl,H/'openair1/PHY/impl_defs_top.h')
intro=r'''/* Offline only. Exact OAI function bodies below; logging disabled after official headers.
 * Parameters use actual official structs, not replicated ABI. No PBCH decoder invoked.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <sys/stat.h>
#include "PHY/defs_nr_UE.h"
#include "PHY/MODULATION/modulation_UE.h"
#include "PHY/NR_UE_TRANSPORT/nr_transport_proto_ue.h"
#include "PHY/NR_REFSIG/pss_nr.h"
#include "PHY/NR_REFSIG/sss_nr.h"
#include "nr-uesoftmodem.h"
#undef LOG_D
#undef LOG_I
#undef LOG_W
#undef LOG_E
#define LOG_D(...) ((void)0)
#define LOG_I(C,F,...) fprintf(stderr,F,##__VA_ARGS__)
#define LOG_W(C,F,...) fprintf(stderr,F,##__VA_ARGS__)
#define LOG_E(C,F,...) fprintf(stderr,F,##__VA_ARGS__)
#define INITIAL_SSS_NR 7
static log_t replay_log;
log_t *g_log=&replay_log;
int T_stdout=1;volatile int *T_freelist_head;T_cache_t *T_cache;int *T_active;
void logRecord_mt(const char*f,const char*fn,int l,int c,int level,const char*fmt,...) { abort(); }
int32_t write_file_matlab(const char*a,const char*b,const void*c,int d,int e,unsigned int f,int g) { abort(); }
static softmodem_params_t replay_softmodem;
softmodem_params_t *get_softmodem_params(void) { return &replay_softmodem; }
void exit_function(const char *f,const char *fn,const int line,const char *s,const int flag) { fprintf(stderr,"ASSERT %s:%d %s %s\n",f,line,fn,s);abort(); }
static void (*real_dft)(int16_t*,int16_t*,unsigned char),(*real_idft)(int16_t*,int16_t*,unsigned char);
static void dispatch_dft(uint8_t n,int16_t*x,int16_t*y,unsigned char s) { if(n!=DFT_4096)abort();real_dft(x,y,s); }
static void dispatch_idft(uint8_t n,int16_t*x,int16_t*y,unsigned char s) { if(n!=IDFT_4096)abort();real_idft(x,y,s); }
dftfunc_t dft=dispatch_dft;idftfunc_t idft=dispatch_idft;
'''
main=r'''
int main(int argc,char **argv) {
 if(argc!=6) {fprintf(stderr,"usage: replay LIBDFTS IQ_C16 PRBS NOMINAL_HZ SHIFT\n");return 64;}
 int prbs=atoi(argv[3]),shift=atoi(argv[5]);int64_t nominal=strtoll(argv[4],0,10);
 if((prbs!=217&&prbs!=273)||shift<0||shift>3)return 65;
 void *lib=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);if(!lib){fprintf(stderr,"dlopen %s\n",dlerror());return 66;}
 int (*init)(void)=dlsym(lib,"dfts_autoinit");real_dft=dlsym(lib,"dft4096");real_idft=dlsym(lib,"idft4096");if(!init||!real_dft||!real_idft)return 67;init();
 FILE *in=fopen(argv[2],"rb");if(!in)return 68;fseek(in,0,SEEK_END);size_t bytes=ftell(in);rewind(in);
 const int frame=1228800,N=4096;int frames=bytes/(frame*4);if(frames<1||frames>4||bytes!=(size_t)frames*frame*4)return 69;
 c16_t *original=NULL,*data=NULL;if(posix_memalign((void**)&original,64,bytes+N*4)||posix_memalign((void**)&data,64,bytes+N*4))return 70;
 memset(original,0,bytes+N*4);if(fread(original,1,bytes,in)!=bytes)return 71;fclose(in);
 uint64_t clipped=0;
 for(size_t k=0;k<bytes/2;k++){int x=((int16_t*)original)[k]*(1<<shift);if(x>32767){x=32767;clipped++;}if(x< -32768){x=-32768;clipped++;}((int16_t*)original)[k]=x;}
 c16_t pssTime[3][4096] __attribute__((aligned(64)));int first=4096-prbs*6,ssb=prbs==273?1488:1152;
 for(int n=0;n<3;n++)generate_pss_nr_time(4096,first,n,ssb,pssTime[n]);
 setenv("DPDKRF_IQ_DIAGNOSTICS","1",1);
 for(int f=0;f<frames;f++){
  memcpy(data,original,bytes+N*4);c16_t *rx[]={data+(size_t)f*frame};c16_t freq[4][1][4096] __attribute__((aligned(64)));memset(freq,0,sizeof(freq));
  nr_ssb_search_params_t p={.dl_CarrierFreq=nominal,.sampling_rate=122880000,.slots_per_frame=20,.slots_per_subframe=2,.numerology_index=1,.ofdm_symbol_size=4096,.ofdm_offset_divisor=8,.nb_antennas_rx=1,.symbols_per_slot=14,.first_carrier_offset=first,.N_RB_DL=prbs,.rxdata_size=frame,.rxdata=rx,.nb_prefix_samples=288,.nb_prefix_samples0=352,.ssb_start_subcarrier=ssb,.subcarrier_spacing=30000,.samples_per_slot_wCP=14*4096,.target_nid_cell=-1,.exclude_nid_cell=-1,.apply_freq_offset=true,.fo_flag=true,.rxdataF=freq,.pssTime=pssTime};
  bool found=nr_search_ssb_common(&p);
  printf("{\"frame\":%d,\"shift\":%d,\"clipped\":%lu,\"pss_success\":%s,\"pss_pos\":%d,\"pss_nid2\":%d,\"pss_freq_offset\":%d,\"pss_peak_db\":%d,\"pss_avg_db\":%d,\"sss_success\":%s,\"sss_metric\":%d,\"sss_pci\":%d,\"sss_phase\":%d,\"sss_freq_offset\":%d,\"common_search_success\":%s,\"pbch_attempted\":false}\n",f,shift,clipped,p.pss_res.success?"true":"false",p.pss_res.pos,p.pss_res.nid2,p.pss_res.freq_offset,p.pss_res.peak,p.pss_res.avg,p.sss_res.success?"true":"false",p.sss_res.metric,p.sss_res.nid_cell,p.sss_res.phase,p.sss_res.freq_offset,found?"true":"false");
 }
 free(original);free(data);dlclose(lib);return 0;
}
'''
(OUT/'sync_replay.c').write_text(intro+'\n\n'.join(blocks)+main,encoding='utf-8',newline='\n')
shutil.copyfile(H/'openair1/PHY/TOOLS/cdot_prod.c',OUT/'cdot_prod.c');shutil.copyfile(H/'openair1/PHY/TOOLS/dB_routines.c',OUT/'dB_routines.c');shutil.copyfile('audit_vendor_rf/quantization_own_ue_source/openair1/PHY/TOOLS/log2_approx.c',OUT/'log2_approx.c')
(R/'exact-function-provenance.json').write_text(json.dumps({'functions':proof,'no_pbch':True,'generated_source_sha256':hashlib.sha256((OUT/'sync_replay.c').read_bytes()).hexdigest()},indent=2)+'\n',encoding='utf-8')
print('Generated exact function harness:',len(blocks))
