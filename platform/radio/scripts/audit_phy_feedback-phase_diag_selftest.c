#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static unsigned report_rows;
static void capture_log(const char *fmt, ...)
{
  char line[1024];
  va_list ap;
  va_start(ap, fmt);
  int n = vsnprintf(line, sizeof(line), fmt, ap);
  va_end(ap);
  assert(n > 0 && (size_t)n < sizeof(line));
  assert(strstr(line, "PHY_PHASE tag="));
  report_rows++;
}
#define OAI_PHASE_DIAG_LOG(...) capture_log(__VA_ARGS__)
#include "nr_phase_diag.h"
static nr_phase_diag_state_t concurrent;
static void *worker(void *ignored)
{
  (void)ignored;
  for (int i = 0; i < 50000; i++)
    nr_phase_diag_record(&concurrent, "CONCURRENT", 1, 19, i % 2 == 0);
  return NULL;
}
int main(int argc, char **argv)
{
  int enabled = argc == 2 && strcmp(argv[1], "enabled") == 0;
  assert(setenv("OAI_PHASE_DIAG", enabled ? "1" : "0", 1) == 0);
  static nr_phase_diag_state_t state;
  const int slots[] = {7, 8, 9, 17, 18, 19};
  for (int frame = 0; frame < 1024; frame++)
    for (unsigned i = 0; i < sizeof(slots) / sizeof(slots[0]); i++)
      nr_phase_diag_record(&state, "TDD", frame, slots[i], frame % 4 == 0 && slots[i] % 10 == 7);
  nr_phase_diag_record(&state, "BAD", -1, 7, true);
  nr_phase_diag_record(&state, "BAD", 1024, 7, true);
  nr_phase_diag_record(&state, "BAD", 0, -1, true);
  nr_phase_diag_record(&state, "BAD", 0, 160, true);
  for (int p = 0; p < 8; p++)
    for (int s = 0; s < 160; s++) {
      unsigned long long wanted = enabled && (s == 7 || s == 8 || s == 9 || s == 17 || s == 18 || s == 19) ? 128 : 0;
      assert(state.total[p][s] == wanted);
      assert(state.failed[p][s] == (p % 4 == 0 && s % 10 == 7 ? wanted : 0));
    }
  assert(enabled ? report_rows == 19 : report_rows == 0);
  nr_phase_diag_record(&state, "TDD", 0, 7, false); /* SFN wrap must produce another report. */
  assert(enabled ? report_rows == 25 : report_rows == 0);
  pthread_t threads[4];
  for (int i = 0; i < 4; i++) assert(pthread_create(&threads[i], NULL, worker, NULL) == 0);
  for (int i = 0; i < 4; i++) assert(pthread_join(threads[i], NULL) == 0);
  assert(concurrent.total[1][19] == (enabled ? 200000u : 0u));
  assert(concurrent.failed[1][19] == (enabled ? 100000u : 0u));
  printf("phase_diag_selftest mode=%s passed\n", enabled ? "enabled" : "disabled");
  return 0;
}
