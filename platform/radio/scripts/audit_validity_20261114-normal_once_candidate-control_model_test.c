/* No DPDK/EAL/radio initialization: actual private header state-machine test. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdatomic.h>
#include <stddef.h>
#include <assert.h>
#include <signal.h>
#include <sys/wait.h>
#include <sys/resource.h>
#include "dpdkrf_lib.h"
static PC_MSG_SET_HW gDpdkCtrl[128];
static _Atomic unsigned gCtrlSendCnt,gCtrlRecvCnt;
#include "vendor_rf_ue_control.h"
static unsigned checks;
#define CHECK(x) do{assert(x);checks++;}while(0)
static void expect_abort(int kind){
 pid_t pid=fork();assert(pid>=0);
 if(!pid){
  struct rlimit r={0,0};setrlimit(RLIMIT_CORE,&r);
  if(kind==1)uec_expire_ns=0;
  else {PC_MSG_SET_HW*p=uec_begin();memset(p,0,sizeof(*p));p->debugMode=51;uec_publish();}
  (void)uec_tick(0);_exit(99);
 }
 int status;waitpid(pid,&status,0);CHECK(WIFSIGNALED(status)&&WTERMSIG(status)==SIGABRT);
}
int main(void){
 PC_MSG_SET_HW p={0};p.debugMode=51;
 unsetenv("DPDKRF_DIAGNOSTIC_NORMAL_ONCE");CHECK(!uec_safe(&p));
 setenv("DPDKRF_DIAGNOSTIC_NORMAL_ONCE","1",1);setenv("DPDKRF_UE_CTRL_RELIABLE","1",1);
 CHECK(uec_safe(&p));
 for(unsigned i=0;i<sizeof(p);i++){
  if(i>=offsetof(PC_MSG_SET_HW,debugMode)&&i<offsetof(PC_MSG_SET_HW,debugMode)+sizeof(p.debugMode))continue;
  PC_MSG_SET_HW q=p;((unsigned char*)&q)[i]^=1;CHECK(!uec_safe(&q));
 }
 const int bad_modes[]={0,31,71,81,91,3824};
 for(unsigned i=1;i<sizeof(bad_modes)/sizeof(*bad_modes);i++){PC_MSG_SET_HW q={0};q.debugMode=bad_modes[i];CHECK(!uec_safe(&q));}
 PC_MSG_SET_HW*q=uec_begin();*q=p;uec_publish();
 CHECK(uec_tick(1)==NULL);CHECK(uec_tick(0)==&gDpdkCtrl[0]);
 CHECK(uec_attempts==1&&uec_probe_sent==1&&uec_probe_queued==1);
 for(unsigned i=0;i<1000;i++){uec_due_ns=0;CHECK(uec_tick(0)==NULL);}
 CHECK(uec_attempts==1&&uec_probe_sent==1&&uec_retries_total==0);
 expect_abort(1);
 PC_MSG_SET_HW ack={0};ack.header=CTRL_MSG_HEADER;ack.cmd=CTRL_MSG_ID_SET_HW;ack.tail=CTRL_MSG_TAIL;
 CHECK(uec_accept(&ack)==1);gCtrlRecvCnt++;
 CHECK(uec_probe_observed==1);expect_abort(2);
 q=uec_begin();memset(q,0,sizeof(*q));uec_publish();
 CHECK(uec_tick(0)==&gDpdkCtrl[1]);uec_due_ns=0;CHECK(uec_tick(0)==&gDpdkCtrl[1]);
 CHECK(uec_probe_sent==1&&uec_retries_total==1);CHECK(uec_accept(&ack)==1);gCtrlRecvCnt++;
 unsigned out[3];dpdkrf_probe_normal_counters(out);CHECK(out[0]==1&&out[1]==1&&out[2]==1);
 printf("NORMAL_ONCE_MODEL passed checks=%u normal_tx=1 GET_retry_preserved=1 timeout_abort=1 duplicate_normal_abort=1 no_EAL_or_RF=1\n",checks);return 0;
}
