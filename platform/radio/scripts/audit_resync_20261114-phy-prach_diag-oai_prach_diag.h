#ifndef OAI_PRACH_DIAG_H
#define OAI_PRACH_DIAG_H

/* Default OFF; cold PRACH-only evidence, never changes samples or power. */
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static inline unsigned oai_prach_diag_take(atomic_uint *counter)
{
  const char *option = getenv("DPDKRF_PRACH_DIAGNOSTICS");
  if (!option || strcmp(option, "1") != 0)
    return 0;
  const unsigned seen = atomic_load_explicit(counter, memory_order_relaxed);
  /* Two bounded sites (MAC and generator), each emits at most 16 events.
   * No waiting for another task, allocation, disk write or new shared ABI. */
  if (seen >= 16)
    return 0;
  /* A racing task may increment past16, but never emits event>16. This is
   * bounded (no retry loop), and all future calls return at the load above. */
  const unsigned previous = atomic_fetch_add_explicit(counter, 1, memory_order_relaxed);
  return previous < 16 ? previous + 1 : 0;
}

typedef struct {
  unsigned components;
  unsigned nonzero_components;
  unsigned peak_component;
  uint64_t sum_squared_components;
} oai_prach_diag_window;

/* Only first <=256 useful complex samples, explicitly NOT whole PRACH RMS. */
static inline oai_prach_diag_window oai_prach_diag_first256(const int16_t *iq, unsigned complex_samples)
{
  if (complex_samples > 256)
    complex_samples = 256;
  oai_prach_diag_window result = {.components = 2 * complex_samples};
  for (unsigned i = 0; i < result.components; ++i) {
    const int32_t value = iq[i];
    const uint32_t magnitude = value < 0 ? (uint32_t)(-value) : (uint32_t)value;
    result.nonzero_components += value != 0;
    if (magnitude > result.peak_component)
      result.peak_component = magnitude;
    result.sum_squared_components += (uint64_t)((int64_t)value * value);
  }
  return result;
}

#endif
