/* Diagnostic-only sample-generation tags. Does not change any IQ sample.
 * Eight probes per 2048-sample channel-0 packet; this is not a full-payload proof.
 * Each tag is absolute sample time + 1; zero means no published write.
 */
#ifndef VENDOR_RF_TX_GENERATION_H
#define VENDOR_RF_TX_GENERATION_H
#include <stdint.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#define DPDKRF_GEN_FRAME 1228800U
#define DPDKRF_GEN_PACKET 2048U
#define DPDKRF_GEN_STEP 256U
#define DPDKRF_GEN_PROBES (DPDKRF_GEN_PACKET/DPDKRF_GEN_STEP)
#define DPDKRF_GEN_TAGS (DPDKRF_GEN_FRAME/DPDKRF_GEN_STEP)
#ifdef DPDKRF_TX_GEN_DEFINE
_Atomic uint64_t dpdkrf_gen_tags[DPDKRF_GEN_TAGS];
_Atomic uint64_t dpdkrf_gen_publications;
_Atomic int dpdkrf_gen_loop_delay;
int dpdkrf_gen_enabled;
#else
extern _Atomic uint64_t dpdkrf_gen_tags[DPDKRF_GEN_TAGS];
extern _Atomic uint64_t dpdkrf_gen_publications;
extern _Atomic int dpdkrf_gen_loop_delay;
extern int dpdkrf_gen_enabled;
#endif

/* Called once before starting the DPDK worker. */
static inline void dpdkrf_gen_configure(unsigned frame,unsigned packet,int loop_delay) {
  const char *v=getenv("DPDKRF_TX_GENERATION_DIAG");
  dpdkrf_gen_enabled=v && strcmp(v,"1")==0;
  if (!dpdkrf_gen_enabled) return;
  if(frame!=DPDKRF_GEN_FRAME || packet!=DPDKRF_GEN_PACKET || loop_delay<0 || (unsigned)loop_delay>DPDKRF_GEN_FRAME) {
    fprintf(stderr,"DPDKRF_TX_GENERATION incompatible layout frame=%u packet=%u delay=%d\n",frame,packet,loop_delay);
    abort();
  }
  for(unsigned i=0;i<DPDKRF_GEN_TAGS;i++) atomic_store_explicit(&dpdkrf_gen_tags[i],0,memory_order_relaxed);
  atomic_store_explicit(&dpdkrf_gen_publications,0,memory_order_relaxed);
  atomic_store_explicit(&dpdkrf_gen_loop_delay,loop_delay,memory_order_relaxed);
  printf("DPDKRF_TX_GENERATION enabled=1 version=2 frame=%u probes=%u stride=%u initial_loop_delay=%d\n",frame,DPDKRF_GEN_PROBES,DPDKRF_GEN_STEP,loop_delay);
}

/* Called only after both channel-0 memcpy segments have completed. The ring
 * offset is the ACTUAL destination of the original write, not timestamp % F.
 * Probe selection therefore exposes misaddressed writes instead of hiding them.
 */
static inline void dpdkrf_gen_publish(unsigned ring_offset,unsigned count,uint64_t timestamp,int loop_delay) {
  if(!dpdkrf_gen_enabled) return;
  if(ring_offset>DPDKRF_GEN_FRAME || count>DPDKRF_GEN_FRAME || timestamp>UINT64_MAX-count-1) abort();
  if(loop_delay<0 || (unsigned)loop_delay>DPDKRF_GEN_FRAME) abort();
  /* dpdk_device_start changes the real delay AFTER the DPDK worker starts.
   * Publish the delay used by this OAI write instead of trusting startup's
   * initial zero. With destination timestamp-delay, packet time t carries
   * samples whose original OAI timestamp is t+delay. */
  atomic_store_explicit(&dpdkrf_gen_loop_delay,loop_delay,memory_order_release);
  unsigned first=(DPDKRF_GEN_STEP-ring_offset%DPDKRF_GEN_STEP)%DPDKRF_GEN_STEP;
  for(unsigned rel=first;rel<count;rel+=DPDKRF_GEN_STEP) {
    unsigned physical=(ring_offset+rel)%DPDKRF_GEN_FRAME;
    atomic_store_explicit(&dpdkrf_gen_tags[physical/DPDKRF_GEN_STEP],timestamp+rel+1,memory_order_release);
  }
  atomic_fetch_add_explicit(&dpdkrf_gen_publications,1,memory_order_relaxed);
}

static inline void dpdkrf_gen_snapshot(uint64_t packet_sample,uint64_t tags[DPDKRF_GEN_PROBES]) {
  unsigned base=(packet_sample%DPDKRF_GEN_FRAME)/DPDKRF_GEN_STEP;
  for(unsigned j=0;j<DPDKRF_GEN_PROBES;j++)
    tags[j]=atomic_load_explicit(&dpdkrf_gen_tags[(base+j)%DPDKRF_GEN_TAGS],memory_order_acquire);
}

/* Before/after reads bracket the payload copy into the mbuf. Counts are packet
 * categories, mutually exclusive; changed takes precedence over old/missing.
 * A fresh probe can still coexist with corruption elsewhere in the payload.
 */
static inline void dpdkrf_gen_observe(uint64_t t,const uint64_t before[DPDKRF_GEN_PROBES]) {
  static uint64_t calls, fresh, missing, stale, future, changed;
  static unsigned details[4]; /* missing/stale/future/changed: at most 2 each */
  uint64_t after[DPDKRF_GEN_PROBES];dpdkrf_gen_snapshot(t,after);
  unsigned absent=0,old=0,ahead=0,raced=0;
  int loop_delay=atomic_load_explicit(&dpdkrf_gen_loop_delay,memory_order_acquire);
  for(unsigned j=0;j<DPDKRF_GEN_PROBES;j++) {
    uint64_t expected=t+(unsigned)loop_delay+j*DPDKRF_GEN_STEP+1;
    raced+=before[j]!=after[j];
    absent+=before[j]==0;
    old+=before[j]!=0 && before[j]<expected;
    ahead+=before[j]>expected;
  }
  if(raced) changed++; else if(absent) missing++; else if(old) stale++; else if(ahead) future++; else fresh++;
  unsigned category=raced?3:absent?0:old?1:2;
  if((raced||absent||old||ahead) && details[category]<2 && atomic_load_explicit(&dpdkrf_gen_publications,memory_order_relaxed)>0) {
    printf("DPDKRF_TX_GENERATION_DETAIL time=%lu loop_delay=%d category=%s missing_probes=%u stale_probes=%u future_probes=%u changed_probes=%u tags=",t,loop_delay,raced?"changed":absent?"missing":old?"stale":"future",absent,old,ahead,raced);
    for(unsigned j=0;j<DPDKRF_GEN_PROBES;j++) printf("%s%lu",j?",":"",before[j]);
    printf(" delta_vs_expected=");
    for(unsigned j=0;j<DPDKRF_GEN_PROBES;j++) {
      uint64_t expected=t+(unsigned)loop_delay+j*DPDKRF_GEN_STEP+1;
      if(!before[j]) printf("%sNA",j?",":"");
      else if(before[j]>=expected) printf("%s+%lu",j?",":"",before[j]-expected);
      else printf("%s-%lu",j?",":"",expected-before[j]);
    }
    printf("\n");details[category]++;
  }
  if(++calls==60000) {
    printf("DPDKRF_TX_GENERATION packets=%lu all_probe_fresh=%lu missing=%lu stale=%lu future=%lu changed_during_copy=%lu writes=%lu last_time=%lu loop_delay=%d\n",calls,fresh,missing,stale,future,changed,atomic_load_explicit(&dpdkrf_gen_publications,memory_order_relaxed),t,loop_delay);
    calls=fresh=missing=stale=future=changed=0;
  }
}
#endif
