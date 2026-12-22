#include <assert.h>
#include <stdio.h>
typedef struct { int *privateNBpdus; } fapi_nr_ul_config_request_pdu_t;
#define AssertFatal(c, ...) assert(c)
void remove_ul_config_last_item(fapi_nr_ul_config_request_pdu_t *pdu)
{
  AssertFatal(pdu && pdu->privateNBpdus && *pdu->privateNBpdus > 0, "Invalid UL config removal\n");
  // Remove the rejected PDU from the count, without moving the shared-count pointer.
  (*pdu->privateNBpdus)--;
}
void buggy_remove(fapi_nr_ul_config_request_pdu_t *pdu)
{
  pdu->privateNBpdus--;
}
int main(void) {
 int counts[4]={7,7,2,7}; fapi_nr_ul_config_request_pdu_t p={&counts[2]};
 buggy_remove(&p); assert(counts[2]==2 && p.privateNBpdus==&counts[1]);
 for(int n=1;n<=16;n++) { counts[2]=n;p.privateNBpdus=&counts[2];
   for(int i=n;i>0;i--) { remove_ul_config_last_item(&p);assert(counts[2]==i-1);assert(p.privateNBpdus==&counts[2]);assert(counts[1]==7 && counts[3]==7); }
 }
 puts("reproduced pointer bug; rejected-PDU removal tests1..16 passed");
 return 0;
}
