/* Private one-normal-work command probe; default plan never initializes EAL.
 * No reset, keepalive change, calibration, saveDefault or other RF SET. */
#define _GNU_SOURCE
#include <rte_eal.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <unistd.h>
#include <time.h>
#include <sys/stat.h>
#include <dlfcn.h>
#include <limits.h>
#include "dpdkrf_lib.h"
extern int64_t lastFrameIdxRx[2];
extern void dpdkrf_probe_normal_counters(unsigned out[3]);
static void die(int n){(void)n;_exit(124);}
static int loader(int save_maps){
 Dl_info info={0};char actual[PATH_MAX];
 const char*expected="/home/kong/fix_oran/hardware_migration_20261113/private/ue-normal-once-v1/libdpdkrf.so";
 if(!dladdr((void*)dpdkrf_probe_normal_counters,&info)||!info.dli_fname||!realpath(info.dli_fname,actual)||strcmp(actual,expected))return -1;
 printf("UE_NORMAL_LOADER {\"private_lower\":\"%s\",\"symbol\":\"dpdkrf_probe_normal_counters\",\"exact_path_matches\":true}\n",actual);
 if(save_maps){
  FILE*in=fopen("/proc/self/maps","r"),*out=fopen("mapped-libraries.txt","wx");
  if(!in||!out){if(in)fclose(in);if(out)fclose(out);return -2;}
  char b[4096];while(fgets(b,sizeof(b),in))if(fputs(b,out)==EOF){fclose(in);fclose(out);return -3;}
  int bad=ferror(in);fclose(in);if(fclose(out))bad=1;if(bad)return -4;
 }
 return 0;
}
static double mono(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec/1e9;}
static int receive(PC_MSG_SET_HW *a){
 void*p;double until=mono()+3.;
 while(!(p=getCtrlMsg())){if(mono()>until)return -1;usleep(1000);}
 memcpy(a,p,sizeof(*a));
 return a->header==CTRL_MSG_HEADER&&a->cmd==CTRL_MSG_ID_SET_HW&&a->tail==CTRL_MSG_TAIL&&!a->dataReqId?0:-2;
}
static int identity(const PC_MSG_SET_HW*a){
 return a->boardId==310103&&a->hwVersion==0&&a->FpgaVersion==20260309&&a->fpgaDna[0]==0x0070f580&&a->fpgaDna[1]==0x30caf054;
}
static void arr(const char*n,const int32_t*p,unsigned m){printf("\"%s\":[",n);for(unsigned i=0;i<m;i++)printf("%s%d",i?",":"",p[i]);printf("]");}
static void state(const char*phase,const PC_MSG_SET_HW*a){
 int64_t q=__atomic_load_n(&lastFrameIdxRx[0],__ATOMIC_ACQUIRE);
 printf("UE_NORMAL_STATE {\"phase\":\"%s\",\"monotonic_s\":%.9f,\"identity_matches\":%s,\"board_id\":%d,\"hw_version\":%d,\"fpga_version\":%d,\"dna\":[%u,%u,%u,%u],\"debugMode\":%d,\"radioKeepAlive\":%d,\"dataRate\":%d,\"clockMode\":%d,\"rfCaliMode\":%d,\"tx_hz\":%"PRId64",\"rx_hz\":%"PRId64",\"trigInMode\":%d,\"oscAutoAdjMode\":%d,\"oscOffset\":%d,\"raw_rx_packet\":%"PRId64",\"transaction_freshness_proven\":false,",phase,mono(),identity(a)?"true":"false",a->boardId,a->hwVersion,a->FpgaVersion,a->fpgaDna[0],a->fpgaDna[1],a->fpgaDna[2],a->fpgaDna[3],a->debugMode,a->radioKeepAlive,a->dataRate,a->clockMode,a->rfCaliMode,a->txFreq,a->rxFreq,a->trigInMode,a->oscAutoAdjMode,a->oscOffset,q);
 arr("txAtt_dB",a->txAtt_dB,4);printf(",");arr("rxGain_dB",a->rxGain_dB,4);printf(",");arr("exAmp_en_PA_PA_LNA_LNA",a->exAmp_en,4);printf(",");arr("caliCoefRx",a->caliCoefRx,4);printf(",");arr("caliCoefTx",a->caliCoefTx,4);printf(",");arr("trigOutPara",a->trigOutPara,4);printf(",");arr("temp",a->temp,4);puts("}");
}
static int invariant(const PC_MSG_SET_HW*a,const PC_MSG_SET_HW*b){
 return identity(b)&&!memcmp(a->fpgaDna,b->fpgaDna,sizeof(a->fpgaDna))&&a->txFreq==b->txFreq&&a->rxFreq==b->rxFreq&&a->radioKeepAlive==b->radioKeepAlive&&a->dataRate==b->dataRate&&a->clockMode==b->clockMode&&a->rfCaliMode==b->rfCaliMode&&a->oscAutoAdjMode==b->oscAutoAdjMode&&a->oscOffset==b->oscOffset&&a->trigInMode==b->trigInMode&&!memcmp(a->trigOutPara,b->trigOutPara,sizeof(a->trigOutPara))&&!memcmp(a->txAtt_dB,b->txAtt_dB,sizeof(a->txAtt_dB))&&!memcmp(a->rxGain_dB,b->rxGain_dB,sizeof(a->rxGain_dB))&&!memcmp(a->exAmp_en,b->exAmp_en,sizeof(a->exAmp_en))&&!memcmp(a->caliCoefRx,b->caliCoefRx,sizeof(a->caliCoefRx))&&!memcmp(a->caliCoefTx,b->caliCoefTx,sizeof(a->caliCoefTx));
}
int main(int argc,char**argv){
 if(argc==1||(argc==2&&(!strcmp(argv[1],"--plan")||!strcmp(argv[1],"--self-test")))){
  if(loader(0))return 91;
  unsigned counters[3];dpdkrf_probe_normal_counters(counters);if(counters[0]||counters[1]||counters[2])return 90;
  puts("UE_NORMAL_PLAN {\"EAL_started\":false,\"requires\":\"--execute -- EAL_ARGS\",\"command\":\"debugMode51 only\",\"max_lower_submissions\":1,\"required_before_rx_tx_hz\":3349380000,\"no_retry\":true,\"production_lower_changed\":false,\"mode_readback_semantics_unknown\":true}");return 0;
 }
 if(argc<4||strcmp(argv[1],"--execute")||strcmp(argv[2],"--"))return 64;
 setvbuf(stdout,NULL,_IONBF,0);umask(0077);signal(SIGALRM,die);alarm(15);
 if(loader(1))return 92;
 setenv("DPDKRF_UE_CTRL_RELIABLE","1",1);setenv("DPDKRF_DIAGNOSTIC_NORMAL_ONCE","1",1);
 unsetenv("DPDKRF_UE_RX_GENERATION_DIAG");unsetenv("DPDKRF_UE_ALIGNED_TX_LAYOUT");
 int32_t *tx[4]={0},*rx[4]={0};
 for(unsigned i=0;i<4;i++){tx[i]=calloc(FRAME_SAMPLE_NUM+SAMPLE_PER_PACKAGE,4);if(!tx[i])return 65;}
 for(unsigned i=0;i<2;i++){rx[i]=calloc(FRAME_SAMPLE_NUM,4);if(!rx[i])return 66;}
 argv[2]=argv[0];if(rte_eal_init(argc-2,argv+2)<0)return 67;
 if(g_frame_samples_num!=1228800||g_packs_per_frame!=1280)return 68;
 Dpdk_device_init(tx,rx,4,5000);setCtrlMsg(NULL);
 PC_MSG_SET_HW before={0},reply={0},after={0};
 if(receive(&before))return 69;state("before_GET_observation",&before);
 if(!identity(&before)||before.dataRate!=1||before.rxFreq!=INT64_C(3349380000)||before.txFreq!=INT64_C(3349380000))return 70;
 PC_MSG_SET_HW command={0};command.debugMode=51;
 puts("UE_NORMAL_REQUEST debugMode=51 all_other_mutation_fields=0 application_success_not_proven=1");
 setCtrlMsg(&command);
 if(receive(&reply))return 71;state("inflight_command_reply_observation",&reply);
 if(!identity(&reply)||memcmp(before.fpgaDna,reply.fpgaDna,sizeof(before.fpgaDna)))return 75;
 unsigned counters[3];dpdkrf_probe_normal_counters(counters);
 if(counters[0]!=1||counters[1]!=1||counters[2]!=1)return 72;
 setCtrlMsg(NULL);if(receive(&after))return 73;state("after_GET_observation",&after);
 int stable=invariant(&before,&after);
 printf("UE_NORMAL_RESULT {\"queued\":%u,\"lower_submissions\":%u,\"reply_observations\":%u,\"unrequested_state_fields_unchanged\":%s,\"operation_success_proven\":false,\"IQ_recovery_requires_new_capture\":true,\"reset_or_flash_requested\":false,\"outcome_after_interruption_may_be_unknown\":true}\n",counters[0],counters[1],counters[2],stable?"true":"false");
 alarm(0);return stable?0:74;
}
