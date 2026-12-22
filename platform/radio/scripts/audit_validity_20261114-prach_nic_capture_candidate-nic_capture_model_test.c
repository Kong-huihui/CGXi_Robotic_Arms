#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include "lower/vendor_rf_ue_nic_capture.h"
int main(void) {
 assert(!atomic_load(&nctx_enabled));assert(dpdkrf_nic_tx_watch(1,1)==-1);
 nctx_packets=calloc(NCTX_PACKETS,sizeof(*nctx_packets));assert(nctx_packets);
 atomic_store(&nctx_enabled,1);
 unsigned char wire[7730],original[7730];unsigned captures=0;
 const uint64_t firstq=(UINT64_C(1)<<33)-25;
 for(unsigned t=0;t<16;t++) {
  uint64_t start=(firstq+t*200)*960+137,ts=start+1473;
  assert(dpdkrf_nic_tx_watch(ts,61440)==(int)t);
  for(uint64_t q=start/960-1;q<=(start+61440)/960;q++) {
   memset(wire,(int)(q&255),sizeof(wire));
   uint64_t header=UINT64_C(0x1111000000000000)|((int)q&0xffff);
   memcpy(wire+42,&header,8);memcpy(original,wire,sizeof(wire));
   unsigned ring=(unsigned)(q%1280)*960;
   int id=nctx_packet(wire,sizeof(wire),sizeof(wire),1,q,ring,0,0,1473,960);
   assert(!memcmp(wire,original,sizeof(wire)));
   if(id>=0) {
    struct nctx_packet *p=&nctx_packets[id];assert(p->target_id==t&&p->sequence==q&&p->ring_offset==ring);
    assert(!memcmp(p->wire,wire,sizeof(wire)));
    memset(wire,0,sizeof(wire));assert(!memcmp(p->wire,original,sizeof(wire)));
    assert(atomic_load(&p->ready)==1);nctx_accept(id,t%3,3,2);assert(atomic_load(&p->ready)==2);
    assert(p->batch_index==t%3&&p->batch_requested==3&&p->batch_accepted==2);
    uint64_t captured;memcpy(&captured,p->wire+42,8);assert((captured&65535)==(q&65535));
    captures++;
   }
  }
  assert(nctx_masks[t]==255);
 }
 assert(captures==128 && nctx_packet_count==128 && atomic_load(&nctx_count)==16);
 assert(dpdkrf_nic_tx_watch(123,100)==-1);
 assert(nctx_packet(wire,7730,7729,1,firstq,0,0,0,1473,960)==-1);
 assert(nctx_packet(wire,7730,7730,2,firstq,0,0,0,1473,960)==-1);
 assert(nctx_packet(wire,7730,7730,1,firstq,0,1,1,1473,960)==-1);
 assert(nctx_packet(wire,7730,7730,1,firstq,0,0,0,1473,1920)==-1);
 puts("PASS16 targets x8 snapshots; before/after boundaries;2^33 crossing;ring wrap;full wire immutability;partial TX acceptance;port/length/segments guards");
 free(nctx_packets);return 0;
}
