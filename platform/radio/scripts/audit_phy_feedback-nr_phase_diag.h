/* Optional, bounded PHY phase counters. Enable only with OAI_PHASE_DIAG=1.
 * Counts are cumulative; each row has total/failure pairs for frame % 8.
 * Snapshotting is approximate across threads, but counters are never reset.
 */
#ifndef OAI_NR_PHASE_DIAG_H
#define OAI_NR_PHASE_DIAG_H
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifndef OAI_PHASE_DIAG_LOG
#include "common/utils/LOG/log.h"
#define OAI_PHASE_DIAG_LOG(...) LOG_I(PHY, __VA_ARGS__)
#endif

#define NR_PHASE_DIAG_FRAME_MOD 8
#define NR_PHASE_DIAG_SLOTS 160
typedef struct {
  unsigned long long total[NR_PHASE_DIAG_FRAME_MOD][NR_PHASE_DIAG_SLOTS];
  unsigned long long failed[NR_PHASE_DIAG_FRAME_MOD][NR_PHASE_DIAG_SLOTS];
  int last_report_frame_plus_one;
} nr_phase_diag_state_t;

static inline bool nr_phase_diag_enabled(void)
{
  static int cached = -1;
  int value = __atomic_load_n(&cached, __ATOMIC_RELAXED);
  if (value < 0) {
    const char *env = getenv("OAI_PHASE_DIAG");
    value = env != NULL && strcmp(env, "1") == 0;
    __atomic_store_n(&cached, value, __ATOMIC_RELAXED);
  }
  return value != 0;
}

static inline void nr_phase_diag_record(nr_phase_diag_state_t *state,
                                        const char *tag,
                                        int frame,
                                        int slot,
                                        bool failed)
{
  if (!nr_phase_diag_enabled())
    return;
  if (frame < 0 || frame >= 1024 || slot < 0 || slot >= NR_PHASE_DIAG_SLOTS)
    return;
  const int phase = frame % NR_PHASE_DIAG_FRAME_MOD;
  __atomic_fetch_add(&state->total[phase][slot], 1, __ATOMIC_RELAXED);
  if (failed)
    __atomic_fetch_add(&state->failed[phase][slot], 1, __ATOMIC_RELAXED);

  /* At most one report every 256 radio frames (2.56 s), per call-site state.
   * No clock reads, allocations, locks, or log calls on other events.
   * Use cumulative counters so a concurrent update cannot be discarded.
   */
  if (frame & 255)
    return;
  const int report = frame + 1;
  int old = __atomic_load_n(&state->last_report_frame_plus_one, __ATOMIC_RELAXED);
  if (old == report || !__atomic_compare_exchange_n(&state->last_report_frame_plus_one,
                                                   &old, report, false,
                                                   __ATOMIC_RELAXED, __ATOMIC_RELAXED))
    return;
  for (int s = 0; s < NR_PHASE_DIAG_SLOTS; s++) {
    char row[512];
    int used = snprintf(row, sizeof(row), "PHY_PHASE tag=%s report_frame=%d slot=%d", tag, frame, s);
    if (used < 0 || (size_t)used >= sizeof(row))
      continue;
    unsigned long long observations = 0;
    for (int p = 0; p < NR_PHASE_DIAG_FRAME_MOD; p++) {
      const unsigned long long f = __atomic_load_n(&state->failed[p][s], __ATOMIC_RELAXED);
      const unsigned long long t = __atomic_load_n(&state->total[p][s], __ATOMIC_RELAXED);
      observations += t;
      const int added = snprintf(row + used, sizeof(row) - (size_t)used, " p%d=%llu/%llu", p, t, f);
      if (added < 0 || (size_t)added >= sizeof(row) - (size_t)used) {
        used = -1;
        break;
      }
      used += added;
    }
    if (observations && used > 0)
      OAI_PHASE_DIAG_LOG("%s\n", row);
  }
}
#endif
