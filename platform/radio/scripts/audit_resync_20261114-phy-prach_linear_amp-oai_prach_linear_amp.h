#ifndef OAI_PRACH_LINEAR_AMP_H
#define OAI_PRACH_LINEAR_AMP_H

#include <stdint.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

/* Diagnostic compatibility mode, deliberately default OFF.
 * prach_tx_power remains MAC's requested dBm metadata. It is not an RF
 * calibration and is never rewritten by this helper. Controlled mode selects
 * an explicit positive Q15 generator coefficient, independently of that field.
 * This does not implement calibrated open-loop PRACH power control.
 */
static inline int oai_prach_linear_amp_parse(const char *value)
{
  if (value == NULL || value[0] == '\0') return 0;
  if (strcmp(value, "32") == 0) return 32;
  if (strcmp(value, "64") == 0) return 64;
  if (strcmp(value, "128") == 0) return 128;
  return -1;
}

static inline int16_t oai_prach_select_linear_amp(int16_t requested_dbm,
                                                int frame,
                                                unsigned slot,
                                                unsigned preamble)
{
  static atomic_int cached = ATOMIC_VAR_INIT(-2);
  static atomic_uint records = ATOMIC_VAR_INIT(0);
  int selected = atomic_load_explicit(&cached, memory_order_acquire);
  if (selected == -2) {
    selected = oai_prach_linear_amp_parse(getenv("DPDKRF_PRACH_LINEAR_AMP"));
    AssertFatal(selected >= 0, "DPDKRF_PRACH_LINEAR_AMP must be unset, 32, 64, or 128\n");
    int expected = -2;
    if (atomic_compare_exchange_strong_explicit(&cached, &expected, selected,
                                                memory_order_acq_rel, memory_order_acquire)) {
      if (selected != 0)
        LOG_I(PHY, "PRACH_LINEAR_AMP_INIT enabled=1 q15_coefficient=%d requested_dbm_unchanged=1 calibrated_rf_dbm=0\n", selected);
    } else {
      selected = expected;
    }
  }
  if (selected == 0) return requested_dbm;
  /* PRACH cold path only. At most 16 call records, no waveform scan/thread. */
  if (atomic_load_explicit(&records, memory_order_relaxed) < 16) {
    unsigned record = atomic_fetch_add_explicit(&records, 1, memory_order_relaxed);
    if (record < 16)
      LOG_I(PHY,
            "PRACH_LINEAR_AMP_CALL record=%u frame=%d slot=%u preamble=%u requested_dbm=%d q15_coefficient=%d\n",
            record + 1, frame, slot, preamble, (int)requested_dbm, selected);
  }
  return (int16_t)selected;
}
#endif
