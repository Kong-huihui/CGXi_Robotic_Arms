/* Receive-side numeric range adaptation only. No transmitter/control changes. */
#ifndef OWN_GNB_RX_SCALE_H
#define OWN_GNB_RX_SCALE_H
#include <stdint.h>
#include <stddef.h>
#include <limits.h>
static inline uint64_t own_gnb_scale_i16(int16_t *iq, size_t components, unsigned shift)
{
  uint64_t clipped=0;
  if(!shift)return 0;
  for(size_t j=0;j<components;j++){
    int32_t v=(int32_t)iq[j]*(1<<shift);
    clipped+=(v>INT16_MAX || v<INT16_MIN);
    if(v>INT16_MAX)v=INT16_MAX;
    if(v<INT16_MIN)v=INT16_MIN;
    iq[j]=(int16_t)v;
  }
  return clipped;
}
#endif
