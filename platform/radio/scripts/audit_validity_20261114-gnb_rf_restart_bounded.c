/* Bounded wrapper around the existing board-guarded migration API.
 * Default prints a plan and never initializes EAL. --observe issues only the
 * existing startup GET, with zero-IQ heartbeat. --execute queues exactly one
 * nonpersistent RF-board restart through the existing API. No host reboot.
 * A subsequent fresh --observe/capture is needed to establish actual outcome.
 */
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
extern void dpdk_device_start(int,int,int,int,int,int,int);
extern int migration_request_rf_restart(void);
extern int ctrl_getBoardInfo(int32_t*),ctrl_getFreq(int64_t*);
extern int ctrl_getAttTx(int32_t*),ctrl_getAttRx(int32_t*),ctrl_getOsc(int32_t*);
extern int ctrl_getTrigOut(int32_t*),ctrl_getTrigInMode(int32_t*);
extern int ctrl_getCaliCoef(int,int32_t*),ctrl_getCaliTiming(int,int32_t*);
extern int64_t lastFrameIdxRx[2],lastSeqRx[2];
static double mono(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec/1e9;}
static void bounded_exit(int s){(void)s;_exit(124);}
static void array(const char*n,const int32_t*p,unsigned count){printf("\"%s\":[",n);for(unsigned i=0;i<count;i++)printf("%s%d",i?",":"",p[i]);printf("]");}
static void state(const char*phase,int fresh_initial_get){
 int32_t info[4]={0},tx[8]={0},rx[8]={0},osc=0,trig[8]={0},trigin=0,cr[8]={0},ct[8]={0},tr[8]={0},tt[8]={0};
 int64_t f[2]={0};ctrl_getBoardInfo(info);ctrl_getFreq(f);ctrl_getAttTx(tx);ctrl_getAttRx(rx);ctrl_getOsc(&osc);ctrl_getTrigOut(trig);ctrl_getTrigInMode(&trigin);ctrl_getCaliCoef(0,cr);ctrl_getCaliCoef(1,ct);ctrl_getCaliTiming(0,tr);ctrl_getCaliTiming(1,tt);
 int64_t q=__atomic_load_n(&lastFrameIdxRx[0],__ATOMIC_ACQUIRE),raw=__atomic_load_n(&lastSeqRx[0],__ATOMIC_ACQUIRE);
 printf("RF_RESTART_STATE {\"phase\":\"%s\",\"monotonic_s\":%.9f,\"fresh_initial_get\":%s,\"tx_hz\":%"PRId64",\"rx_hz\":%"PRId64",\"raw_rx_sn\":%"PRId64",\"rx_superpacket_boundary\":%"PRId64",\"sample_boundary\":%"PRId64",\"osc\":%d,\"trig_in\":%d,",phase,mono(),fresh_initial_get?"true":"false",f[0],f[1],raw,q,q<0?-1:q*INT64_C(2048),osc,trigin);
 array("board_hw_fpga_eth",info,4);printf(",");array("tx_att",tx,8);printf(",");array("rx_gain",rx,8);printf(",");array("trig_out",trig,8);printf(",");array("coef_rx",cr,8);printf(",");array("coef_tx",ct,8);printf(",");array("timing_rx",tr,8);printf(",");array("timing_tx",tt,8);puts("}");
}
int main(int argc,char**argv){
 if(argc==1||(argc==2&&(!strcmp(argv[1],"--plan")||!strcmp(argv[1],"--self-test")))){
  puts("RF_RESTART_PLAN {\"role\":\"gnb\",\"requires\":\"--execute -- EAL_ARGS\",\"observe_only_option\":\"--observe -- EAL_ARGS\",\"expected_board\":4,\"expected_hw\":82605,\"expected_fpga\":20260907,\"reset_api\":\"migration_request_rf_restart\",\"reset_attempts_max\":1,\"flash_or_saveDefault\":false,\"host_reboot\":false,\"sample_epoch_reset_guaranteed\":false,\"EAL_started\":false}");return 0;
 }
 int execute=!strcmp(argv[1],"--execute");
 if(argc<4||(!execute&&strcmp(argv[1],"--observe"))||strcmp(argv[2],"--"))return 64;
 setvbuf(stdout,NULL,_IONBF,0);umask(0077);signal(SIGALRM,bounded_exit);alarm(20);
 unsetenv("DPDKRF_CONTROL_ONLY"); /* existing vendor zero-IQ heartbeat behavior */
 unsetenv("DPDKRF_GNB_REUSE_RX_MBUF");unsetenv("DPDKRF_GNB_TX_ZERO_CACHE");
 setenv("DPDKRF_GNB_SISO_COPY_MODE","both",1);
 setenv("DPDKRF_PACKET_DIAGNOSTICS","1",1); /* bounded GET+single restart packet dump */
 argv[2]=argv[0];if(rte_eal_init(argc-2,argv+2)<0)return 65;
 dpdk_device_start(4,6,5000,1,1,1,0);
 int32_t info[4]={0};double until=mono()+5.;
 do{ctrl_getBoardInfo(info);if(info[1])break;usleep(1000);}while(mono()<until);
 /* No other command is queued by this probe before this accepted startup GET. */
 if(info[0]!=82605||info[1]!=4||info[2]!=20260907){state("identity_rejected",0);return 66;}
 usleep(20000);state("before",1);
 if(!execute){alarm(0);return 0;}
 /* A single call only. -1 means queue not ready: refuse, do not retry restart. */
 int rc=migration_request_rf_restart();
 printf("RF_RESTART_REQUEST {\"api_return\":%d,\"requests_queued\":%d,\"attempts\":1,\"no_retry\":true,\"operation_success_proven\":false}\n",rc,rc==0);
 if(rc)return 67;
 int64_t old=__atomic_load_n(&lastSeqRx[0],__ATOMIC_ACQUIRE),minimum=old;int decreased=0;
 for(int i=0;i<80;i++){
  usleep(100000);int64_t cur=__atomic_load_n(&lastSeqRx[0],__ATOMIC_ACQUIRE);
  if(cur>=0&&cur<minimum){minimum=cur;decreased=1;}
  if(i==9||i==39||i==79)state("after_request_cached_state",0);
 }
 printf("RF_RESTART_OBSERVATION {\"initial_raw_rx_sn\":%"PRId64",\"minimum_raw_rx_sn\":%"PRId64",\"observed_sequence_decrease\":%s,\"fresh_post_restart_GET_required\":true,\"IQ_recovery_proven\":false}\n",old,minimum,decreased?"true":"false");
 alarm(0);return 0;
}
