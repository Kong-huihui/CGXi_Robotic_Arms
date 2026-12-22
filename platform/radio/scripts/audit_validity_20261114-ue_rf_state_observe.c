/* GET-only control observation through existing vendor transport/API.
 * Direct Dpdk_device_init avoids dpdk_device_start's SET dataRate.
 * Normal zero-IQ return packets are emitted; no upper-layer TX data, RF SET,
 * reset/reboot/flash/calibration/trigger/oscillator write is called here. */
#define _GNU_SOURCE
#include <rte_eal.h>
#include <stdio.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <unistd.h>
#include <time.h>
#include <sys/stat.h>
#include "dpdkrf_lib.h"
extern int64_t lastFrameIdxRx[2];
static void die(int n){(void)n;_exit(124);}
static double mono(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec/1e9;}
static void arr(const char*n,const int32_t*p,unsigned m){printf("\"%s\":[",n);for(unsigned i=0;i<m;i++)printf("%s%d",i?",":"",p[i]);printf("]");}
static void u64arr(const char*n,const uint64_t*p,unsigned m){printf("\"%s\":[",n);for(unsigned i=0;i<m;i++)printf("%s%"PRIu64,i?",":"",p[i]);printf("]");}
int main(int argc,char**argv){
 if(argc==1||(argc==2&&(!strcmp(argv[1],"--plan")||!strcmp(argv[1],"--self-test")))){
  if(sizeof(PC_MSG_SET_HW)!=424)return 90;
  puts("UE_GET_PLAN {\"command\":\"setCtrlMsg(NULL) GET\",\"no_RF_SET\":true,\"zero_IQ_return_packets\":true,\"EAL_started\":false}");return 0;
 }
 if(argc<4||strcmp(argv[1],"--observe")||strcmp(argv[2],"--"))return 64;
 setvbuf(stdout,NULL,_IONBF,0);umask(0077);signal(SIGALRM,die);alarm(15);
 setenv("DPDKRF_UE_CTRL_RELIABLE","1",1);
 unsetenv("DPDKRF_UE_RX_GENERATION_DIAG");unsetenv("DPDKRF_UE_ALIGNED_TX_LAYOUT");
 int32_t *tx[4]={0},*rx[4]={0};
 for(unsigned i=0;i<4;i++){tx[i]=calloc(FRAME_SAMPLE_NUM+SAMPLE_PER_PACKAGE,4);if(!tx[i])return 65;}
 for(unsigned i=0;i<2;i++){rx[i]=calloc(FRAME_SAMPLE_NUM,4);if(!rx[i])return 66;}
 argv[2]=argv[0];if(rte_eal_init(argc-2,argv+2)<0)return 67;
 /* Globals default to rate1 geometry; no setDataRate() hardware command. */
 if(g_frame_samples_num!=1228800||g_packs_per_frame!=1280||g_slot_samples_num!=61440)return 68;
 Dpdk_device_init(tx,rx,4,5000);
 setCtrlMsg(NULL); /* All mutation fields are zero. Reliable path bounds GET retries. */
 PC_MSG_SET_HW ack={0};void*p=NULL;double until=mono()+5.;
 while(!(p=getCtrlMsg())){if(mono()>until){puts("UE_GET_FAILED no_accepted_reply");return 69;}usleep(1000);}
 memcpy(&ack,p,sizeof(ack));
 if(ack.header!=CTRL_MSG_HEADER||ack.cmd!=CTRL_MSG_ID_SET_HW||ack.tail!=CTRL_MSG_TAIL||ack.dataReqId)return 70;
 int match=ack.boardId==310103&&ack.hwVersion==0&&ack.FpgaVersion==20260309;
 int64_t q=__atomic_load_n(&lastFrameIdxRx[0],__ATOMIC_ACQUIRE);
 printf("UE_RF_STATE {\"schema\":1,\"monotonic_s\":%.9f,\"expected_identity_matches\":%s,\"board_id\":%d,\"hw_version\":%d,\"fpga_version\":%d,\"debugMode\":%d,\"radioKeepAlive\":%d,\"clockMode\":%d,\"rfCaliMode\":%d,\"dataRate\":%d,\"tx_hz\":%"PRId64",\"rx_hz\":%"PRId64",\"trigInMode\":%d,\"oscAutoAdjMode\":%d,\"oscOffset\":%d,\"raw_rx_packet\":%"PRId64",\"sample_boundary\":%"PRId64",\"valid_envelope_and_current_reliable_accept\":true,\"transaction_freshness_proven\":false,\"host_RF_SET_commands\":0,",mono(),match?"true":"false",ack.boardId,ack.hwVersion,ack.FpgaVersion,ack.debugMode,ack.radioKeepAlive,ack.clockMode,ack.rfCaliMode,ack.dataRate,ack.txFreq,ack.rxFreq,ack.trigInMode,ack.oscAutoAdjMode,ack.oscOffset,q,q<0?-1:(q+1)*INT64_C(960));
 arr("txAtt_dB",ack.txAtt_dB,4);printf(",");arr("rxGain_dB",ack.rxGain_dB,4);printf(",");arr("exAmp_en_PA_PA_LNA_LNA",ack.exAmp_en,4);printf(",");arr("caliCoefRx",ack.caliCoefRx,4);printf(",");arr("caliCoefTx",ack.caliCoefTx,4);printf(",");arr("trigOutPara",ack.trigOutPara,4);printf(",");u64arr("trigCnt",ack.trigCnt,4);printf(",");u64arr("gpsCnt",ack.gpsCnt,4);printf(",");arr("temp",ack.temp,4);puts("}");
 /* Command-code annotations do not prove that debugMode is a latched status. */
 alarm(0);return match?0:71;
}
