/* Optional gNB transport diagnostics. No sample/sequence/timestamp changes.
 * Nonempty-RX gap combines host scheduling and wire/NIC arrival gaps; it is
 * not a pure CPU-stall measurement. No TSC reads occur in empty RX iterations.
 */
#ifndef VENDOR_RF_POLL_BURST_H
#define VENDOR_RF_POLL_BURST_H
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <rte_cycles.h>

struct dpdkrf_poll_diag {
  int enabled;
  unsigned limit;
  uint64_t hz, previous, start, packets, batches, hist[5];
  uint64_t gap_max, gap_100, gap_133, batch_max, batch_100, batch_133;
};

static inline unsigned dpdkrf_poll_configure(struct dpdkrf_poll_diag *d) {
  memset(d,0,sizeof(*d));
  const char *v=getenv("DPDKRF_POLL_DIAG");
  d->enabled=v && strcmp(v,"1")==0;
  d->limit=64;
  v=getenv("DPDKRF_RX_BURST_LIMIT");
  if(v) {
    char *end;
    unsigned long n=strtoul(v,&end,10);
    if(!*v || *end || n<1 || n>64) {
      fprintf(stderr,"Invalid DPDKRF_RX_BURST_LIMIT (expected 1..64)\n");
      abort();
    }
    d->limit=(unsigned)n;
  }
  if(d->enabled) {
    d->hz=rte_get_tsc_hz();
    if(!d->hz) abort();
  }
  if(d->enabled || d->limit!=64)
    printf("DPDKRF_POLL_CONFIG enabled=%d rx_burst_limit=%u\n",d->enabled,d->limit);
  return d->limit;
}

/* Immediately after a nonempty rte_eth_rx_burst. Timing excludes that RX
 * function itself, includes existing RX decode/copy, packet packing, control
 * handling, and TX submission. The TX measurement ends after rte_eth_tx_burst
 * returns; it does not measure NIC completion or FPGA arrival.
 */
static inline void dpdkrf_poll_begin(struct dpdkrf_poll_diag *d,unsigned n) {
  if(!d->enabled) return;
  uint64_t now=rte_rdtsc();
  if(d->previous) {
    uint64_t gap=now-d->previous;
    if(gap>d->gap_max) d->gap_max=gap;
    d->gap_100+=gap>d->hz/10000;
    d->gap_133+=gap>d->hz*133/1000000;
  }
  d->previous=d->start=now;
  d->packets+=n;
  d->batches++;
  d->hist[n<8?0:n<16?1:n<32?2:n<64?3:4]++;
}

static inline void dpdkrf_poll_end(struct dpdkrf_poll_diag *d) {
  if(!d->enabled) return;
  uint64_t elapsed=rte_rdtsc()-d->start;
  if(elapsed>d->batch_max) d->batch_max=elapsed;
  d->batch_100+=elapsed>d->hz/10000;
  d->batch_133+=elapsed>d->hz*133/1000000;
  if(d->packets>=60000) {
    printf("DPDKRF_POLL_DIAG rx_packets=%" PRIu64 " batches=%" PRIu64
           " burst_1_7=%" PRIu64 " burst_8_15=%" PRIu64
           " burst_16_31=%" PRIu64 " burst_32_63=%" PRIu64 " burst_64=%" PRIu64
           " nonempty_gap_max_us=%.3f nonempty_gap_gt100=%" PRIu64
           " nonempty_gap_gt133=%" PRIu64 " batch_rxcopy_pack_tx_max_us=%.3f"
           " batch_gt100=%" PRIu64 " batch_gt133=%" PRIu64 " rx_limit=%u\n",
           d->packets,d->batches,d->hist[0],d->hist[1],d->hist[2],d->hist[3],d->hist[4],
           d->gap_max*1e6/d->hz,d->gap_100,d->gap_133,
           d->batch_max*1e6/d->hz,d->batch_100,d->batch_133,d->limit);
    d->packets=d->batches=d->gap_max=d->gap_100=d->gap_133=0;
    d->batch_max=d->batch_100=d->batch_133=0;
    memset(d->hist,0,sizeof(d->hist));
    /* Keep previous: the next gap includes any reporting cost. */
  }
}
#endif
