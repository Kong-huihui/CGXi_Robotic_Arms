#ifndef DPDKRF_RING_H
#define DPDKRF_RING_H
#include <stdint.h>
/* The vendor packet poller indexes TX by absolute sample time modulo one frame.
 * Do not use RX's concurrently changing frame origin for burst-prefix writes. */
static inline int dpdkrf_ring_offset(uint64_t timestamp, int delay, int frame_samples)
{
  if (frame_samples <= 0) return -1;
  int64_t offset = (int64_t)(timestamp % (uint64_t)frame_samples)
                   - (int64_t)delay % frame_samples;
  if (offset < 0) offset += frame_samples;
  else if (offset >= frame_samples) offset -= frame_samples;
  return (int)offset;
}
#endif
