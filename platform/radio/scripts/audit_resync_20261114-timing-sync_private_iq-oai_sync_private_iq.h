#ifndef OAI_SYNC_PRIVATE_IQ_H
#define OAI_SYNC_PRIVATE_IQ_H
#include <stddef.h>
#include <stdint.h>
#include <limits.h>

/* Caller supplies c16_t. Only the synchronization search's private copy may
 * be passed here. This changes fixed-point scale, not SNR or RF gain. */
typedef struct {
  size_t complex_samples;
  size_t component_samples;
  size_t clipped_components;
  int32_t peak_input;
  int32_t peak_output;
} oai_sync_private_iq_stats;

static inline int16_t oai_sync_private_iq_x2_component(int16_t in,
                                                      oai_sync_private_iq_stats *stats)
{
  int32_t value = (int32_t)in * 2;
  const int32_t magnitude = in < 0 ? -(int32_t)in : (int32_t)in;
  if (magnitude > stats->peak_input) stats->peak_input = magnitude;
  if (value > INT16_MAX) { value = INT16_MAX; stats->clipped_components++; }
  if (value < INT16_MIN) { value = INT16_MIN; stats->clipped_components++; }
  const int32_t result_magnitude = value < 0 ? -value : value;
  if (result_magnitude > stats->peak_output) stats->peak_output = result_magnitude;
  stats->component_samples++;
  return (int16_t)value;
}

static inline oai_sync_private_iq_stats oai_sync_private_iq_x2(c16_t *data, size_t samples)
{
  oai_sync_private_iq_stats stats = {.complex_samples = samples};
  for (size_t i = 0; i < samples; i++) {
    data[i].r = oai_sync_private_iq_x2_component(data[i].r, &stats);
    data[i].i = oai_sync_private_iq_x2_component(data[i].i, &stats);
  }
  return stats;
}
#endif
