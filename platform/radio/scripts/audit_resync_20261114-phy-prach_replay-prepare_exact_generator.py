"""Prepare offline exact-OAI PRACH generator using actual UE headers/DFT."""
import ast
import hashlib
import json
import shutil
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
SYNC=HERE.parent/'sync_replay'
source=HERE/'private/source'
out=HERE/'private/replay';out.mkdir(parents=True,exist_ok=True)
tree=ast.parse((SYNC/'prepare_exact_sync.py').read_text(encoding='utf-8'))
node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='func')
namespace={'re':__import__('re')};exec(compile(ast.Module(body=[node],type_ignores=[]),'<exact-extractor>','exec'),namespace)
func=namespace['func']
items=[
 (source/'openair1/PHY/NR_TRANSPORT/nr_prach_common.c',['modulo_multiplicative_inverse','nr_fill_du','compute_nr_prach_seq']),
 (source/'common/utils/nr/nr_common.c',['get_PRACH_k_bar','get_prach_K']),
 (ROOT/'audit_resync_20261114/timing/source/ue/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c',['generate_nr_prach']),
]
blocks=[];proof=[]
for p,names in items:
 text=p.read_text(encoding='utf-8')
 for name in names:
  body=func(text,name);blocks.append(body)
  proof.append({'name':name,'source':str(p.relative_to(ROOT)).replace('\\','/'),'source_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'exact_function_text_sha256':hashlib.sha256(body.encode()).hexdigest()})
intro=(SYNC/'private/replay/sync_replay.c').read_text(encoding='utf-8').split('void generate_pss_nr(')[0]
# Use the validated harness support declarations and official ABI only.
assert 'static void dispatch_idft' in intro and 'generate_pss_nr_time' not in intro
intro=intro.replace('#define INITIAL_SSS_NR 7','#include "PHY/NR_TRANSPORT/nr_prach.h"\n#define INITIAL_SSS_NR 7')
main=r'''
int main(int argc,char **argv) {
 if(argc!=5){fprintf(stderr,"usage: prach-gen LIBDFTS OUTPUTDIR AMP PRBS\n");return64;}
 const int amp=atoi(argv[3]),prbs=atoi(argv[4]);if(amp< -32768||amp>32767||(prbs!=217&&prbs!=273))return65;
 void*lib=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);if(!lib){fprintf(stderr,"%s\n",dlerror());return66;}
 int(*init)(void)=dlsym(lib,"dfts_autoinit");real_dft=dlsym(lib,"dft4096");real_idft=dlsym(lib,"idft4096");if(!init||!real_dft||!real_idft)return67;init();
 PHY_VARS_NR_UE *ue=calloc(1,sizeof(*ue));if(!ue)return68;
 NR_DL_FRAME_PARMS *fp=&ue->frame_parms;
 fp->N_RB_UL=prbs;fp->N_RB_DL=prbs;fp->ofdm_symbol_size=4096;fp->samples_per_subframe=122880;
 fp->slots_per_subframe=2;fp->slots_per_frame=20;fp->numerology_index=1;fp->nb_prefix_samples=288;fp->nb_prefix_samples0=352;
 fp->nb_antennas_tx=1;fp->nb_antennas_rx=1;
 ue->prach_vars[0]=calloc(1,sizeof(*ue->prach_vars[0]));if(!ue->prach_vars[0])return68;
 fapi_nr_prach_config_t *cfg=&ue->nrUE_config.prach_config;
 cfg->prach_sequence_length=1;cfg->prach_sub_c_spacing=1;cfg->num_prach_fd_occasions=1;
 cfg->num_prach_fd_occasions_list=calloc(1,sizeof(*cfg->num_prach_fd_occasions_list));if(!cfg->num_prach_fd_occasions_list)return68;
 cfg->num_prach_fd_occasions_list[0].prach_root_sequence_index=1;cfg->num_prach_fd_occasions_list[0].num_root_sequences=13;cfg->num_prach_fd_occasions_list[0].k1=0;
 fapi_nr_ul_config_prach_pdu *p=&ue->prach_vars[0]->prach_pdu;
 p->prach_tx_power=amp;p->prach_format=5;p->root_seq_id=1;p->num_cs=27;p->prach_slot=19;p->prach_start_symbol=0;p->restricted_set=0;
 c16_t *data=NULL;if(posix_memalign((void**)&data,64,61440*sizeof(*data)))return68;c16_t *tx[]={data};
 for(int pre=0;pre<64;pre++){
  memset(data,0,61440*sizeof(*data));p->ra_PreambleIndex=pre;
  int energy=generate_nr_prach(ue,0,1,19,tx);
  char path[1024];snprintf(path,sizeof(path),"%s/preamble-%02d.iq16",argv[2],pre);
  FILE*f=fopen(path,"wb");if(!f)return69;if(fwrite(data,sizeof(*data),61440,f)!=61440)return70;fclose(f);
  unsigned peak=0,nz=0;for(int i=0;i<122880;i++){int v=((int16_t*)data)[i];unsigned a=v<0?-v:v;if(a>peak)peak=a;nz+=v!=0;}
  printf("{\"preamble\":%d,\"amp\":%d,\"prbs\":%d,\"sample_rate\":122880000,\"slot\":19,\"start_symbol\":0,\"root_index\":1,\"ncs\":27,\"nzc\":139,\"dftlen\":4096,\"cp_samples\":1216,\"copies\":4,\"first_fft_bin\":%d,\"waveform_samples\":17600,\"file_complex_samples\":61440,\"nonzero_components\":%u,\"peak\":%u,\"energy_first256\":%d}\n",pre,amp,prbs,4096-prbs*6+2,nz,peak,energy);
 }
 free(data);free(cfg->num_prach_fd_occasions_list);free(ue->prach_vars[0]);free(ue);dlclose(lib);return0;
}
'''
for n in range(71):main=main.replace('return'+str(n)+';', 'return '+str(n)+';')
(out/'prach_generator.c').write_text(intro+'\n\n'.join(blocks)+main,encoding='utf-8',newline='\n')
shutil.copyfile(source/'openair1/PHY/TOOLS/signal_energy.c',out/'signal_energy.c')
header_target=HERE/'private/extra_headers/openair1/PHY/NR_TRANSPORT/nr_prach.h';header_target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source/'openair1/PHY/NR_TRANSPORT/nr_prach.h',header_target)
manifest={'functions':proof,'actual_structs':'existing actual UE header bundle','actual_DFT_sha256':'9b93909586b77b2be05c1e75770fe36271c76acc8c43dfe15d986919501f338b','generated_sha256':hashlib.sha256((out/'prach_generator.c').read_bytes()).hexdigest(),'configuration_scope':'A2,mu1,root index1,NCS27 (ZCZ12 table),unrestricted,slot19,symbol0,273/217PRB,122.88Msps; no RF/EAL','initial_validation':'Pending compile and comparison against captured actual writer IQ; normalization/CFO may differ.'}
(HERE/'generator-provenance.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(json.dumps(manifest,indent=2))
