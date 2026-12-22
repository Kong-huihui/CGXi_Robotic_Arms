#define PLC_EXPLICIT_TEST_INIT
#include "nr_private_llr_capture.h"

static plc_metadata_t fixture(unsigned mcs,bool success)
{
  const unsigned a[]={118896,131176,143400},c[]={15,16,18},f[]={496,224,456},rate[]={5170,5670,6160};
  plc_metadata_t m={.G=235872,.A=a[mcs-19],.BG=1,.C=c[mcs-19],.K=8448,.Z=384,.F=f[mcs-19],
    .Qm=6,.layers=1,.mcs=mcs,.mcs_table=0,.target_code_rate_x10=rate[mcs-19],.nb_rb=273,
    .symbol_count=13,.dmrs_mask=2052,.dmrs_cdm_groups=1,.max_iterations=8,
    .first_rx=1,.clear_soft_history=true,.online_tb_crc_ok=success,.accepted=success,
    .online_processed_segments=success?c[mcs-19]:0};
  m.first_rE2=m.C-(m.G/6)%m.C;
  for(unsigned r=0;r<m.C;r++){m.E[r]=6*(m.G/(6*m.C)+(r>=m.first_rE2));m.R[r]=13;m.completed[r]=success;}
  return m;
}
static int16_t llr[PLC_G_MAX];
static void *stress(void *unused)
{
  (void)unused;
  for(unsigned i=0;i<3000;i++){plc_metadata_t m=fixture(19+i%3,(i/3)%2);plc_offer(&m,llr);}
  return NULL;
}
int main(int argc,char **argv)
{
  if(argc!=3)return 2;
  for(unsigned i=0;i<PLC_G_MAX;i++)llr[i]=(int16_t)((i%61)-30);
  if(!strcmp(argv[1],"disabled")){plc_metadata_t m=fixture(19,true);plc_offer(&m,llr);return atomic_load(&plc_state.sequence)!=0;}
  if(!strcmp(argv[1],"bad_directory"))return plc_begin(argv[2])?1:0;
  if(!plc_begin(argv[2]))return 3;
  if(!strcmp(argv[1],"normal")){
    for(unsigned mcs=19;mcs<=21;mcs++)for(unsigned success=0;success<2;success++)for(unsigned i=0;i<2;i++){
      plc_metadata_t m=fixture(mcs,success);plc_offer(&m,llr);struct timespec w={.tv_nsec=15000000};nanosleep(&w,0);
    }
  }else if(!strcmp(argv[1],"invalid")){
    plc_metadata_t m=fixture(19,true);m.G=PLC_G_MAX+1;plc_offer(&m,llr);m=fixture(19,true);m.rv=2;plc_offer(&m,llr);
    m=fixture(19,true);m.C=33;plc_offer(&m,llr);
  }else if(!strcmp(argv[1],"stress")){
    pthread_t t[4];for(int i=0;i<4;i++)pthread_create(&t[i],0,stress,0);for(int i=0;i<4;i++)pthread_join(t[i],0);
  }else return 2;
  plc_finish();
  if(atomic_load(&plc_state.sequence)>12||atomic_load(&plc_state.written)!=atomic_load(&plc_state.sequence)||atomic_load(&plc_state.io_errors))return 4;
  if(!strcmp(argv[1],"normal")&&atomic_load(&plc_state.written)!=12)return 5;
  if(!strcmp(argv[1],"invalid")&&(atomic_load(&plc_state.invalid)!=3||atomic_load(&plc_state.written)))return 6;
  printf("{\"case\":\"%s\",\"passed\":true,\"written\":%u,\"full\":%u}\n",argv[1],atomic_load(&plc_state.written),atomic_load(&plc_state.full));return 0;
}
