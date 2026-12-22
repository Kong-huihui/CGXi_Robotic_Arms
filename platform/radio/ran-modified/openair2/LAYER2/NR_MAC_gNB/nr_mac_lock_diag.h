/* Diagnostic only; include after nr_mac_gNB.h in selected MAC translation units. */
#ifndef OAI_NR_MAC_LOCK_DIAG_H
#define OAI_NR_MAC_LOCK_DIAG_H
#include <pthread.h>
void nr_mac_lock_diag_init(void);
void nr_mac_lock_diag_context(int frame, int slot);
void nr_mac_lock_diag_stage(const char *next_stage);
int nr_mac_lock_diag_lock(pthread_mutex_t *lock, const char *site, int line);
int nr_mac_lock_diag_unlock(pthread_mutex_t *lock, const char *site, int line);
#undef NR_SCHED_LOCK
#define NR_SCHED_LOCK(lock) do { \
  int rc = nr_mac_lock_diag_lock((lock), __func__, __LINE__); \
  AssertFatal(rc == 0, "scheduler mutex lock returned %d\n", rc); \
} while (0)
#undef NR_SCHED_UNLOCK
#define NR_SCHED_UNLOCK(lock) do { \
  int rc = nr_mac_lock_diag_unlock((lock), __func__, __LINE__); \
  AssertFatal(rc == 0, "scheduler mutex unlock returned %d\n", rc); \
} while (0)
#endif
