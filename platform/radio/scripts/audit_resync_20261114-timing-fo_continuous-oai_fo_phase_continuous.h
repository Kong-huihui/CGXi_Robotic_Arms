#ifndef OAI_FO_PHASE_CONTINUOUS_H
#define OAI_FO_PHASE_CONTINUOUS_H
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

/* Explicit experiment. This changes the digital oscillator only, never its
 * estimated frequency, timestamps, gains, CRC or scheduling decisions. */
static inline int oai_fo_phase_continuous_enabled(void)
{
  static atomic_int cached_mode = ATOMIC_VAR_INIT(-1);
  int mode = atomic_load_explicit(&cached_mode, memory_order_acquire);
  if (mode >= 0)
    return mode;
  const char *s = getenv("OAI_FO_PHASE_CONTINUOUS");
  const int value = !s || !*s || !strcmp(s, "0") ? 0 : !strcmp(s, "1") ? 1 : -1;
  AssertFatal(value >= 0, "OAI_FO_PHASE_CONTINUOUS must be unset, 0 or 1\n");
  int expected = -1;
  if (atomic_compare_exchange_strong_explicit(&cached_mode, &expected, value,
                                               memory_order_acq_rel, memory_order_acquire)) {
    if (value)
      fprintf(stderr, "FO_PHASE_CONTINUOUS_INIT mode=1 chunk=128 lut_phases=512 immutable_base=1 timestamp_api_unchanged=1\n");
    return value;
  }
  return expected;
}
#endif
