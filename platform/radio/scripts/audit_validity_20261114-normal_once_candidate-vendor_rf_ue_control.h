/* UE SET_HW has no echoed transaction ID. This verifies observed state, not
 * request freshness. Included only by drv_if.c after queue declarations. */
#ifndef VENDOR_RF_UE_CONTROL_H
#define VENDOR_RF_UE_CONTROL_H
#include <pthread.h>
#include <stdlib.h>
#include <errno.h>
#include <time.h>
#include <stdatomic.h>

static pthread_mutex_t uec_producer = PTHREAD_MUTEX_INITIALIZER;
static _Atomic int uec_enable = -1;
static _Atomic int uec_failed;
static _Atomic unsigned uec_attempts_total, uec_retries_total;
static unsigned uec_rejected;
static int uec_pending;
static unsigned uec_index, uec_attempts;
static uint64_t uec_due_ns, uec_expire_ns;
static PC_MSG_SET_HW uec_target;
static _Atomic uint64_t uec_observed_words[sizeof(PC_MSG_SET_HW)/8];
static _Atomic unsigned uec_observed_serial;
_Static_assert(sizeof(PC_MSG_SET_HW)%8 == 0, "control word alignment");

static int uec_enabled(void) {
  int v=__atomic_load_n(&uec_enable,__ATOMIC_ACQUIRE);
  if(v>=0) return v;
  const char *s=getenv("DPDKRF_UE_CTRL_RELIABLE");
  v=s && !strcmp(s,"1");
  if(s && strcmp(s,"0") && strcmp(s,"1")) abort();
  __atomic_store_n(&uec_enable,v,__ATOMIC_RELEASE);
  return v;
}
static uint64_t uec_now(void) {
  struct timespec t;
  if(clock_gettime(CLOCK_MONOTONIC,&t)) abort();
  return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;
}
static void uec_fail(const char *why) {
  __atomic_store_n(&uec_failed,1,__ATOMIC_RELEASE);
  fprintf(stderr,"DPDKRF_UE_CONTROL_FAILURE reason=%s queued=%u completed=%u attempts=%u retries=%u\n",
          why,__atomic_load_n(&gCtrlSendCnt,__ATOMIC_ACQUIRE),
          __atomic_load_n(&gCtrlRecvCnt,__ATOMIC_ACQUIRE),uec_attempts_total,uec_retries_total);
  fflush(stderr);
  abort(); /* A live radio must not continue after control failure. */
}
static PC_MSG_SET_HW *uec_begin(void) {
  if(uec_enabled()) {
    pthread_mutex_lock(&uec_producer); /* Never acquired by DPDK polling. */
    unsigned q=__atomic_load_n(&gCtrlSendCnt,__ATOMIC_RELAXED);
    unsigned r=__atomic_load_n(&gCtrlRecvCnt,__ATOMIC_ACQUIRE);
    if(q-r>=128) uec_fail("queue_full");
    return &gDpdkCtrl[q%128];
  }
  return &gDpdkCtrl[gCtrlSendCnt%128];
}
static void uec_publish(void) {
  if(uec_enabled()) {
    __atomic_add_fetch(&gCtrlSendCnt,1,__ATOMIC_RELEASE);
    pthread_mutex_unlock(&uec_producer);
  } else gCtrlSendCnt++;
}
static void uec_cancel(void) {
  if(uec_enabled()) pthread_mutex_unlock(&uec_producer);
}
/* Private diagnostic extension: normal-work51 only, explicitly enabled.
 * It does not authorize stop/restart/reboot/calibration or any persistent field.
 * No request ID exists: acceptance counts a matching-envelope observation,
 * not proof that the hardware applied the normal-work command. */
static _Atomic unsigned uec_probe_queued, uec_probe_sent, uec_probe_observed;
static int uec_probe_normal_message(const PC_MSG_SET_HW *p) {
  const char *v=getenv("DPDKRF_DIAGNOSTIC_NORMAL_ONCE");
  if(!v || strcmp(v,"1") || p->debugMode!=51) return 0;
  PC_MSG_SET_HW rest=*p;
  rest.header=rest.cmd=rest.tail=rest.crc=rest.debugMode=0;
  const unsigned char *b=(const unsigned char *)&rest;
  for(unsigned i=0;i<sizeof(rest);i++) if(b[i]) return 0;
  return 1;
}
void dpdkrf_probe_normal_counters(unsigned out[3]) {
  out[0]=atomic_load(&uec_probe_queued);out[1]=atomic_load(&uec_probe_sent);
  out[2]=atomic_load(&uec_probe_observed);
}

static int uec_safe(const PC_MSG_SET_HW *p) {
  if((p->header && p->header!=CTRL_MSG_HEADER) || (p->cmd && p->cmd!=CTRL_MSG_ID_SET_HW) ||
     (p->tail && p->tail!=CTRL_MSG_TAIL) || p->crc) return 0;
  PC_MSG_SET_HW rest=*p;
  rest.header=rest.cmd=rest.tail=rest.crc=0;
  if(p->debugMode) {
    if(!uec_probe_normal_message(p)) return 0;
    rest.debugMode=0;
  }
  if(p->dataRate && p->dataRate!=51 && p->dataRate!=52 && p->dataRate!=54 && p->dataRate!=58) return 0;
  rest.dataRate=0;
  if((p->txFreq && p->txFreq<=1000000) || (p->rxFreq && p->rxFreq<=1000000)) return 0;
  rest.txFreq=rest.rxFreq=0;
  for(int i=0;i<4;i++) {
    uint32_t tx=p->txAtt_dB[i], rx=p->rxGain_dB[i];
    if(tx && ((tx>>24)!=51 || (tx&0xffffff)>40)) return 0;
    if(rx && ((rx>>24)!=51 || (rx&0xffffff)>30)) return 0;
    rest.txAtt_dB[i]=rest.rxGain_dB[i]=0;
  }
  /* Current startup only disables trigger output. Do not infer encoding for
   * enabled triggering, clocks, oscillator-relative helpers, reset or flash. */
  if(p->trigOutPara[0] && p->trigOutPara[0]!=31) return 0;
  rest.trigOutPara[0]=0;
  const unsigned char *b=(const unsigned char *)&rest;
  for(unsigned i=0;i<sizeof(rest);i++) if(b[i]) return 0;
  return 1;
}
static void uec_merge(const PC_MSG_SET_HW *p) {
  if(p->dataRate) uec_target.dataRate=p->dataRate;
  if(p->txFreq) uec_target.txFreq=p->txFreq;
  if(p->rxFreq) uec_target.rxFreq=p->rxFreq;
  for(int i=0;i<4;i++) {
    if(p->txAtt_dB[i]) uec_target.txAtt_dB[i]=p->txAtt_dB[i];
    if(p->rxGain_dB[i]) uec_target.rxGain_dB[i]=p->rxGain_dB[i];
  }
  if(p->trigOutPara[0]) uec_target.trigOutPara[0]=p->trigOutPara[0];
}
static unsigned uec_mismatch(const PC_MSG_SET_HW *want,const PC_MSG_SET_HW *got) {
  unsigned bad=0;
  if(want->txFreq && want->txFreq!=got->txFreq) bad|=1;
  if(want->rxFreq && want->rxFreq!=got->rxFreq) bad|=2;
  if(want->dataRate && want->dataRate-50!=got->dataRate) bad|=4;
  for(int i=0;i<4;i++) {
    if(want->txAtt_dB[i] && (want->txAtt_dB[i]&0xffff)!=got->txAtt_dB[i]) bad|=8;
    if(want->rxGain_dB[i] && (want->rxGain_dB[i]&0xffff)!=got->rxGain_dB[i]) bad|=16;
  }
  if(want->trigOutPara[0] && want->trigOutPara[0]!=got->trigOutPara[0]) bad|=32;
  return bad;
}
static void *uec_tick(uint64_t rxseq) {
  if(rxseq%PACK_NUM_PER_DATA_INT) return NULL;
  unsigned done=__atomic_load_n(&gCtrlRecvCnt,__ATOMIC_ACQUIRE);
  unsigned queued=__atomic_load_n(&gCtrlSendCnt,__ATOMIC_ACQUIRE);
  if(!uec_pending && done==queued) return NULL;
  uint64_t now=uec_now();
  if(!uec_pending) {
    uec_index=done;
    PC_MSG_SET_HW *p=&gDpdkCtrl[done%128];
    if(!uec_safe(p)) uec_fail("unsupported_non_idempotent_command");
    if(p->debugMode==51 && atomic_fetch_add(&uec_probe_queued,1)!=0)
      uec_fail("diagnostic_normal_repeat_forbidden");
    p->header=CTRL_MSG_HEADER;p->cmd=CTRL_MSG_ID_SET_HW;
    p->tail=CTRL_MSG_TAIL;p->crc=0;
    uec_merge(p);
    uec_pending=1;uec_attempts=0;uec_due_ns=now;
    uec_expire_ns=now+1500000000ull;
  }
  if(now>=uec_expire_ns) uec_fail("ack_state_timeout");
  if(uec_attempts && gDpdkCtrl[uec_index%128].debugMode==51) return NULL; /* never retransmit normal51 */
  if(now<uec_due_ns) return NULL;
  if(uec_attempts>=6) return NULL;
  if(uec_attempts) {
    __atomic_add_fetch(&uec_retries_total,1,__ATOMIC_RELAXED);
    fprintf(stderr,"DPDKRF_UE_CONTROL_RETRY index=%u attempt=%u\n",uec_index,uec_attempts+1);
  }
  if(gDpdkCtrl[uec_index%128].debugMode==51) {
    if(atomic_fetch_add(&uec_probe_sent,1)!=0) uec_fail("diagnostic_normal_tx_repeat");
    fprintf(stderr,"DPDKRF_DIAGNOSTIC_NORMAL_ONCE attempt=1 no_retry=1 debugMode=51 other_mutation_fields=0\n");
  }
  uec_attempts++;__atomic_add_fetch(&uec_attempts_total,1,__ATOMIC_RELAXED);
  uec_due_ns=now+200000000ull;
  return &gDpdkCtrl[uec_index%128];
}
static int uec_accept(const PC_MSG_SET_HW *p) {
  if(!uec_pending || p->header!=CTRL_MSG_HEADER || p->tail!=CTRL_MSG_TAIL ||
     p->cmd!=CTRL_MSG_ID_SET_HW || p->dataReqId!=0 || uec_mismatch(&uec_target,p)) {
    if(uec_rejected++<8) fprintf(stderr,"DPDKRF_UE_CONTROL_IGNORED pending=%d mismatch=%u\n",uec_pending,uec_pending?uec_mismatch(&uec_target,p):0);
    return 0;
  }
  /* Atomic words avoid a C data race with the cold-path barrier reader. */
  __atomic_add_fetch(&uec_observed_serial,1,__ATOMIC_SEQ_CST);
  for(unsigned i=0;i<sizeof(*p)/8;i++) {
    uint64_t w;memcpy(&w,(const char *)p+i*8,8);
    __atomic_store_n(&uec_observed_words[i],w,__ATOMIC_SEQ_CST);
  }
  __atomic_add_fetch(&uec_observed_serial,1,__ATOMIC_SEQ_CST);
  if(gDpdkCtrl[uec_index%128].debugMode==51) atomic_fetch_add(&uec_probe_observed,1);
  uec_pending=0;
  return 1;
}
static int uec_snapshot(PC_MSG_SET_HW *p) {
  unsigned a=__atomic_load_n(&uec_observed_serial,__ATOMIC_SEQ_CST);
  if(!a || a%2) return 0;
  for(unsigned i=0;i<sizeof(*p)/8;i++) {
    uint64_t w=__atomic_load_n(&uec_observed_words[i],__ATOMIC_SEQ_CST);
    memcpy((char *)p+i*8,&w,8);
  }
  return a==__atomic_load_n(&uec_observed_serial,__ATOMIC_SEQ_CST);
}
/* New optional symbol; adapter discovers it only when reliable mode requested. */
int dpdkrf_ue_control_barrier(const char *phase,int64_t rx_hz,int64_t tx_hz,
                            int rate,int rx_gain,int tx_att,int trigger,unsigned timeout_ms) {
  if(!uec_enabled()) return -1;
  PC_MSG_SET_HW want={0}, got={0};
  want.rxFreq=rx_hz;want.txFreq=tx_hz;want.dataRate=50+rate;want.trigOutPara[0]=trigger;
  for(int i=0;i<4;i++) {want.rxGain_dB[i]=0x33000000|rx_gain;want.txAtt_dB[i]=0x33000000|tx_att;}
  unsigned target=__atomic_load_n(&gCtrlSendCnt,__ATOMIC_ACQUIRE);
  uint64_t until=uec_now()+(uint64_t)timeout_ms*1000000ull;
  int ok=0;
  do {
    if(__atomic_load_n(&uec_failed,__ATOMIC_ACQUIRE)) break;
    if(__atomic_load_n(&gCtrlRecvCnt,__ATOMIC_ACQUIRE)>=target && uec_snapshot(&got) && !uec_mismatch(&want,&got)) {ok=1;break;}
    usleep(1000); /* Caller is startup/sync thread, never DPDK poll. */
  } while(uec_now()<until);
  fprintf(stderr,"DPDKRF_UE_CONTROL_STATE {\"phase\":\"%s\",\"state_verified\":%s,\"queued_target\":%u,\"completed\":%u,\"attempts\":%u,\"retries\":%u,\"mismatch_mask\":%u,\"expected\":{\"rx_hz\":%ld,\"tx_hz\":%ld,\"rate\":%d,\"rx_gain\":[%d,%d,%d,%d],\"tx_att\":[%d,%d,%d,%d],\"trigger\":%d},\"observed\":{\"rx_hz\":%ld,\"tx_hz\":%ld,\"rate\":%d,\"rx_gain\":[%d,%d,%d,%d],\"tx_att\":[%d,%d,%d,%d],\"trigger\":%d}}\n",
    phase,ok?"true":"false",target,__atomic_load_n(&gCtrlRecvCnt,__ATOMIC_ACQUIRE),
    __atomic_load_n(&uec_attempts_total,__ATOMIC_RELAXED),__atomic_load_n(&uec_retries_total,__ATOMIC_RELAXED),uec_mismatch(&want,&got),
    rx_hz,tx_hz,rate,rx_gain,rx_gain,rx_gain,rx_gain,tx_att,tx_att,tx_att,tx_att,trigger,
    got.rxFreq,got.txFreq,got.dataRate,got.rxGain_dB[0],got.rxGain_dB[1],got.rxGain_dB[2],got.rxGain_dB[3],got.txAtt_dB[0],got.txAtt_dB[1],got.txAtt_dB[2],got.txAtt_dB[3],got.trigOutPara[0]);
  fflush(stderr);
  return ok?0:-1;
}
#endif
