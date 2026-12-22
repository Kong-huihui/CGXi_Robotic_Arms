#ifndef OWN_UE_TX_OBSERVER_H
#define OWN_UE_TX_OBSERVER_H
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#define OWN_TX_BINS 2048
static int own_tx_factor=16;
typedef struct {
  _Atomic uint64_t calls, components, clipped, first_wall_ns;
} own_tx_bin;
static own_tx_bin own_tx_bins[OWN_TX_BINS];
/* The original scaling/clipping loop supplies its already-computed count.
 * No additional per-sample arithmetic, RF control or signal modification. */
static void own_tx_observe(uint64_t sample_timestamp, uint64_t components, uint64_t clipped) {
  uint64_t bin = sample_timestamp / (122880000ULL * 5);
  if (bin >= OWN_TX_BINS) bin = OWN_TX_BINS - 1;
  own_tx_bin *b = &own_tx_bins[bin];
  if (!atomic_load_explicit(&b->first_wall_ns, memory_order_relaxed)) {
    struct timespec t; clock_gettime(CLOCK_REALTIME, &t);
    uint64_t empty=0, now=(uint64_t)t.tv_sec*1000000000ULL+(uint64_t)t.tv_nsec;
    atomic_compare_exchange_strong_explicit(&b->first_wall_ns,&empty,now,memory_order_relaxed,memory_order_relaxed);
  }
  atomic_fetch_add_explicit(&b->calls,1,memory_order_relaxed);
  atomic_fetch_add_explicit(&b->components,components,memory_order_relaxed);
  atomic_fetch_add_explicit(&b->clipped,clipped,memory_order_relaxed);
}
static void own_tx_observer_final(void) {
  uint64_t calls=0, components=0, clipped=0;
  for (unsigned i=0;i<OWN_TX_BINS;i++) {
    uint64_t c=atomic_load(&own_tx_bins[i].calls),n=atomic_load(&own_tx_bins[i].components),q=atomic_load(&own_tx_bins[i].clipped);
    if (!c) continue;
    calls+=c;components+=n;clipped+=q;
    fprintf(stderr,"OWN_UE_TX_BIN bin=%u calls=%lu components=%lu clipped=%lu first_wall_ns=%lu\n",i,c,n,q,atomic_load(&own_tx_bins[i].first_wall_ns));
  }
  fprintf(stderr,"OWN_UE_TX_FINAL calls=%lu components=%lu clipped=%lu observer_only=1 scale_factor=%d\n",calls,components,clipped,own_tx_factor);
}
#endif
