#ifndef OAI_UL_OUTCOME_DIAG_H
#define OAI_UL_OUTCOME_DIAG_H
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Called only under the existing MAC scheduler lock. Never follows payload
 * pointers, changes a decoder/HARQ result, or prints on the per-PDU path.
 * Atomic export fields also make a late atexit snapshot data-race-free if a
 * shutdown overlaps a final callback. A snapshot need not be simultaneous. */
typedef struct {
  int f,s,pid,round,pass,dtx,cqi,rssi,mcs,rb_start,rb_size,tbs,start,len,dmrs,k2,tda,grant_f,grant_s;
  unsigned rnti;
  uint64_t call;
} oai_ul_diag_record;
static struct {
  int initialized, enabled;
  _Atomic uint64_t calls, invalid;
  _Atomic uint64_t count[2][40][4][3]; /* all/after5000, parity+slot, round, pass/fail/DTX subset */
  oai_ul_diag_record failures[100], successes[40];
  _Atomic unsigned failures_published, successes_published;
  unsigned success_seen[40];
} oai_ul_diag;

static void oai_ul_diag_emit_record(const char *kind,const oai_ul_diag_record *r) {
  printf("OAI_UL_OUTCOME_SAMPLE kind=%s call=%lu f=%d s=%d rnti=%u pid=%d round=%d pass=%d dtx=%d cqi=%d rssi=%d mcs=%d rb_start=%d rb_size=%d tbs_bytes=%d start=%d len=%d dmrs=%d k2=%d tda=%d grant_f=%d grant_s=%d\n",
    kind,r->call,r->f,r->s,r->rnti,r->pid,r->round,r->pass,r->dtx,r->cqi,r->rssi,r->mcs,r->rb_start,r->rb_size,r->tbs,r->start,r->len,r->dmrs,r->k2,r->tda,r->grant_f,r->grant_s);
}
static void oai_ul_diag_export(void) {
  if (!oai_ul_diag.enabled) return;
  const unsigned nf=atomic_load_explicit(&oai_ul_diag.failures_published,memory_order_acquire);
  const unsigned ns=atomic_load_explicit(&oai_ul_diag.successes_published,memory_order_acquire);
  printf("OAI_UL_OUTCOME_FINAL schema=1 calls=%lu invalid=%lu warmup_calls=5000 failures_saved=%u successes_saved=%u scope=shutdown_snapshot\n",
    atomic_load(&oai_ul_diag.calls),atomic_load(&oai_ul_diag.invalid),nf,ns);
  for(unsigned w=0;w<2;w++) for(unsigned p=0;p<40;p++) for(unsigned r=0;r<4;r++) {
    uint64_t ok=atomic_load(&oai_ul_diag.count[w][p][r][0]);
    uint64_t fail=atomic_load(&oai_ul_diag.count[w][p][r][1]);
    uint64_t dtx=atomic_load(&oai_ul_diag.count[w][p][r][2]);
    if(ok||fail||dtx) printf("OAI_UL_OUTCOME_BUCKET window=%s parity=%u slot=%u round=%u ok=%lu fail=%lu dtx=%lu\n",
      w?"after5000":"all",p/20,p%20,r,ok,fail,dtx);
  }
  for(unsigned i=0;i<nf;i++) oai_ul_diag_emit_record("fail",&oai_ul_diag.failures[i]);
  for(unsigned i=0;i<ns;i++) oai_ul_diag_emit_record("success_phase",&oai_ul_diag.successes[i]);
  fflush(stdout);
}
static int oai_ul_diag_enabled(void) {
  if(!oai_ul_diag.initialized) {
    oai_ul_diag.initialized=1;
    const char *env=getenv("OAI_UL_OUTCOME_DIAG");
    if(env && *env && strcmp(env,"0") && strcmp(env,"1")) {
      fprintf(stderr,"OAI_UL_OUTCOME_DIAG invalid value\n");abort();
    }
    oai_ul_diag.enabled=env && !strcmp(env,"1");
    if(oai_ul_diag.enabled) {
      if(atexit(oai_ul_diag_export)) abort();
      printf("OAI_UL_OUTCOME_INIT schema=1 enabled=1 warmup_calls=5000 failure_limit=100 success_phase_limit=40 export=atexit\n");
      fflush(stdout);
    }
  }
  return oai_ul_diag.enabled;
}
static void oai_ul_diag_observe(oai_ul_diag_record r) {
  r.call=atomic_fetch_add_explicit(&oai_ul_diag.calls,1,memory_order_relaxed)+1;
  if(r.f<0||r.f>=1024||r.s<0||r.s>=20||r.round<0||r.round>=4) {
    atomic_fetch_add_explicit(&oai_ul_diag.invalid,1,memory_order_relaxed);return;
  }
  const unsigned p=(r.f&1)*20+r.s;
  for(unsigned w=0;w<2;w++) {
    if(w && r.call<=5000) continue;
    atomic_fetch_add_explicit(&oai_ul_diag.count[w][p][r.round][r.pass?0:1],1,memory_order_relaxed);
    if(r.dtx) atomic_fetch_add_explicit(&oai_ul_diag.count[w][p][r.round][2],1,memory_order_relaxed);
  }
  if(r.call<=5000) return;
  if(!r.pass) {
    unsigned n=atomic_load_explicit(&oai_ul_diag.failures_published,memory_order_relaxed);
    if(n<100) {oai_ul_diag.failures[n]=r;atomic_store_explicit(&oai_ul_diag.failures_published,n+1,memory_order_release);}
  } else if(!oai_ul_diag.success_seen[p]) {
    unsigned n=atomic_load_explicit(&oai_ul_diag.successes_published,memory_order_relaxed);
    if(n<40) {oai_ul_diag.success_seen[p]=1;oai_ul_diag.successes[n]=r;atomic_store_explicit(&oai_ul_diag.successes_published,n+1,memory_order_release);}
  }
}
#endif
