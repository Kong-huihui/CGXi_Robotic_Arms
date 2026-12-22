#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include "vendor_rf_gnb_ring.h"
int main(void) {
  const int f=1228800,d=93;
  const uint64_t epoch=3644129280000ULL;
  assert(epoch%f==0);
  assert(dpdkrf_gnb_tx_ring_offset(epoch,d,f)==f-d);
  assert(dpdkrf_gnb_tx_ring_offset(epoch+92,d,f)==f-1);
  assert(dpdkrf_gnb_tx_ring_offset(epoch+93,d,f)==0);
  assert(dpdkrf_gnb_tx_ring_offset(epoch-61440,d,f)==f-61440-d);
  assert(dpdkrf_gnb_tx_ring_offset(0,d,f)==f-d);
  assert(dpdkrf_gnb_tx_ring_offset(UINT64_MAX,d,f)==(int)((UINT64_MAX%f+f-d)%f));
  assert(dpdkrf_gnb_tx_ring_offset(epoch,0,f)==0);
  assert(dpdkrf_gnb_tx_ring_offset(epoch,-93,f)==93);
  assert(dpdkrf_gnb_tx_ring_offset(epoch,d,0)==-1);
  unsigned checks=9;
  /* Independently define OAI timestamp by the packet's actual sample time.
   * A packet sample T must fetch the value labelled by OAI timestamp T+93.
   * Cover packet/frame boundaries, all8 channels, >32-bit packet sequences.
   */
  for(uint64_t q=1779360000ULL;q<1779361200ULL;q++) {
    for(unsigned channel=0;channel<8;channel++) {
      uint64_t seq=q*8+channel;
      for(int j=0;j<2048;j+=31) {
        uint64_t t=(seq>>3)*2048+j;
        int expected=(int)((q%600)*2048+j);
        assert(dpdkrf_gnb_tx_ring_offset(t+d,d,f)==expected);
        checks++;
      }
    }
  }
  /* Preserve old addressing wherever old output was valid; remove only
   * dependence on the mutable RX frame origin and its boundary rejection.
   */
  for(int relative=-2*f;relative<3*f;relative+=317) {
    int old=relative-d;
    if(old>=f) old-=f;
    if(old>=0 && old<f) {
      assert(dpdkrf_gnb_tx_ring_offset(epoch+relative,d,f)==old);
      checks++;
    }
  }
  printf("PASS: %u gNB-only calibration, packet chronology, wrap, epoch, and old-valid-address checks\n",checks);
  return 0;
}
