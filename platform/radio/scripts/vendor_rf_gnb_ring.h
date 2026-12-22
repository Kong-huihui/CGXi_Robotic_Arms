#ifndef VENDOR_RF_GNB_RING_H
#define VENDOR_RF_GNB_RING_H
#include <stdint.h>
/* gNB ONLY. Its packet reader addresses (packet_sample % frame). The writer
 * must preserve the supplier's calibrated advance by writing OAI sample T at
 * (T - delay) mod frame. UE uses a different layout: its reader already adds
 * delay and its original writer must NOT subtract it again.
 * Reduce before subtraction to avoid unsigned underflow near timestamp zero.
 */
static inline int dpdkrf_gnb_tx_ring_offset(uint64_t timestamp,int delay,int frame) {
  if(frame<=0) return -1;
  int64_t offset=(int64_t)(timestamp%(uint64_t)frame)-(int64_t)delay%frame;
  if(offset<0) offset+=frame;
  else if(offset>=frame) offset-=frame;
  return (int)offset;
}
#endif
