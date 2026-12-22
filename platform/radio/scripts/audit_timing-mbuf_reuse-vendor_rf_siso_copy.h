/* Experimental gNB-only software-copy reductions. Wire packet count, sequence,
 * headers, channel0 IQ, and control payloads are unchanged. Independent bits
 * permit rx-skip, tx-zero, or both. Do not use for calibration/multichannel IQ.
 */
#ifndef VENDOR_RF_SISO_COPY_H
#define VENDOR_RF_SISO_COPY_H
#include <stdatomic.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

enum { DPDKRF_GNB_COPY_OFF=0, DPDKRF_GNB_COPY_RX_SKIP=1, DPDKRF_GNB_COPY_TX_ZERO=2,
       DPDKRF_GNB_COPY_BOTH=DPDKRF_GNB_COPY_RX_SKIP|DPDKRF_GNB_COPY_TX_ZERO };
#ifdef DPDKRF_GNB_SISO_COPY_DEFINE
_Atomic unsigned dpdkrf_gnb_copy_mode;
#else
extern _Atomic unsigned dpdkrf_gnb_copy_mode;
#endif

static inline unsigned dpdkrf_gnb_copy_mode_get(void) {
  return atomic_load_explicit(&dpdkrf_gnb_copy_mode,memory_order_relaxed);
}

/* Called after TX/RX rings have been zeroed, before launching packet worker. */
static inline void dpdkrf_gnb_siso_copy_configure(int tx,int rx,int rate,int attl) {
  const char *v=getenv("DPDKRF_GNB_SISO_COPY_MODE");
  unsigned mode=DPDKRF_GNB_COPY_OFF;
  if(v && *v && strcmp(v,"off")) {
    if(!strcmp(v,"rx-skip")) mode=DPDKRF_GNB_COPY_RX_SKIP;
    else if(!strcmp(v,"tx-zero")) mode=DPDKRF_GNB_COPY_TX_ZERO;
    else if(!strcmp(v,"both")) mode=DPDKRF_GNB_COPY_BOTH;
    else { fprintf(stderr,"Invalid DPDKRF_GNB_SISO_COPY_MODE; use off, rx-skip, tx-zero, or both\n"); abort(); }
  }
  if(mode && (tx!=1 || rx!=1 || rate!=1 || attl!=0)) {
    fprintf(stderr,"DPDKRF_GNB_SISO_COPY requires tx=rx=1, dataRate=1, attl=0; got %d,%d,%d,%d\n",tx,rx,rate,attl);
    abort();
  }
  atomic_store_explicit(&dpdkrf_gnb_copy_mode,mode,memory_order_release);
  if(mode) printf("DPDKRF_GNB_SISO_COPY mode=%s tx=1 rx=1 wire_channels=8 packet_count_unchanged=1\n",v);
}

/* Configuration declaration alone is insufficient: fail if OAI later requests
 * another channel. This preserves the proof that channel1..7 TX remain zero
 * and that skipped RX rings are never read by the active OAI path. */
static inline void dpdkrf_gnb_siso_copy_require_cc(int cc,const char *direction) {
  if(dpdkrf_gnb_copy_mode_get() && cc!=1) {
    fprintf(stderr,"DPDKRF_GNB_SISO_COPY rejected %s cc=%d; stop and disable mode for multichannel use\n",direction,cc);
    abort();
  }
}
#endif
