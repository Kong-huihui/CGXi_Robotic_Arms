#define _GNU_SOURCE
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <limits.h>
#define AssertFatal(cond,...) do { if(!(cond))abort(); } while(0)
#include "vendor_rf_ue_tx_capture.h"
static unsigned scale(const int16_t *in,int16_t *out,unsigned n,int capture) {
  unsigned bits=0;
  for(unsigned j=0;j<n;j++) {
    if(capture)bits|=(unsigned)(uint16_t)in[j];
    int32_t v=(int32_t)in[j]*16;
    if(v>INT16_MAX)v=INT16_MAX;
    if(v<INT16_MIN)v=INT16_MIN;
    out[j]=(int16_t)v;
  }
  return bits;
}
int main(void) {
  unsetenv("DPDKRF_UE_TX_CAPTURE_DIR");utxc_init();assert(!utxc_wanted(16,1));
  assert(!utxc_records && utxc_dirfd==-1);
  int16_t *a=malloc(65536*2),*b=malloc(65536*2),*c=malloc(65536*2);
  for(unsigned i=0;i<65536;i++)a[i]=(int16_t)i;
  assert(!scale(a,b,65536,0));assert(scale(a,c,65536,1)==65535);
  assert(!memcmp(b,c,65536*2));
  utxc_records=calloc(UTXC_MAX_RECORDS,sizeof(*utxc_records));assert(utxc_records);
  atomic_store(&utxc_active,1);
  assert(!utxc_wanted(65537,1));assert(!utxc_wanted(10,2));assert(utxc_wanted(65536,1));
  for(unsigned i=0;i<16;i++) {
    assert(utxc_wanted(100,1));
    utxc_copy(a,b,100,1000+i,UINT64_C(12000000000000)+i,1,7,100);
    struct utxc_record *r=&utxc_records[i];assert(atomic_load(&r->ready));
    assert(r->hardware_timestamp==UINT64_C(12000000000000)+i && r->nsamps==100 && r->lower_return==100 && r->flags==7);
    assert(!memcmp(r->input,a,400) && !memcmp(r->scaled,b,400));
  }
  assert(!utxc_wanted(100,1));
  for(unsigned i=0;i<65536;i++)assert(a[i]==(int16_t)i);
  puts("PASS 65536 int16 scale-equivalence values; OFF no allocation; bounds; all16 immutable records; 64bit timestamps; input unchanged");
  free(a);free(b);free(c);free(utxc_records);return 0;
}
