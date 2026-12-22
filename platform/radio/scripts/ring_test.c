#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include "dpdkrf_ring.h"
int main(void) {
  const int n=1228800;
  assert(dpdkrf_ring_offset(0,0,n)==0);
  assert(dpdkrf_ring_offset(100ULL*n-8,0,n)==n-8);
  assert(dpdkrf_ring_offset(100ULL*n+8,16,n)==n-8);
  assert(dpdkrf_ring_offset(100ULL*n-8,-16,n)==8);
  assert(dpdkrf_ring_offset(UINT64_MAX,0,n)==UINT64_MAX%n);
  assert(dpdkrf_ring_offset(1,0,0)==-1);
  /* Independently compare with both on-wire packet address layouts. */
  for (uint64_t seq=800000000;seq<800050000;seq+=7) {
    uint64_t gnb_packet=seq>>3;
    for (int j=0;j<2048;j+=31)
      assert(dpdkrf_ring_offset(gnb_packet*2048+j,0,n)==(gnb_packet%600)*2048+j);
    for (int j=0;j<960;j+=29)
      assert(dpdkrf_ring_offset(seq*960+j,0,n)==(seq%1280)*960+j);
  }
  puts("PASS: frame-boundary prefixes, signed calibration, long timestamps, both wire layouts");
}
