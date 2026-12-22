/* Default-off instrumentation. Clock reads/logging are absent when disabled.
 * Logging is after releasing the mutex. Owner is a best-effort pre-wait snapshot;
 * an uninstrumented caller appears as owner0 and is not falsely attributed.
 */
#include <stdatomic.h>
#include <stdint.h>
#include <sys/syscall.h>
#include <time.h>
static int mac_lock_diag_enabled;
static atomic_int mac_lock_diag_owner_tid;
static _Atomic(const char *) mac_lock_diag_owner_site;
static atomic_int mac_lock_diag_owner_line;
typedef struct {
  pthread_mutex_t *lock;
  const char *site, *seen_site, *max_wait_owner_site, *max_hold_site;
  uint64_t acquired_ns, wait_ns, calls, slow_events, sum_wait_ns, sum_hold_ns;
  uint64_t max_wait_ns, max_hold_ns, waits_gt200, holds_gt200;
  int tid, line, seen_tid, seen_line, max_wait_owner_tid, max_hold_line;
} mac_lock_diag_tls_t;
static _Thread_local mac_lock_diag_tls_t mac_lock_diag_tls;
static uint64_t mac_lock_diag_now(void)
{
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return (uint64_t)t.tv_sec * 1000000000ULL + t.tv_nsec;
}
void nr_mac_lock_diag_init(void)
{
  const char *env = getenv("OAI_MAC_LOCK_DIAG");
  mac_lock_diag_enabled = env && strcmp(env, "1") == 0;
  if (mac_lock_diag_enabled)
    printf("OAI_MAC_LOCK_DIAG enabled: scheduler/main/ULSCH/UCI; logs after unlock; owner is pre-wait snapshot\n");
}
int nr_mac_lock_diag_lock(pthread_mutex_t *lock, const char *site, int line)
{
  if (!mac_lock_diag_enabled)
    return pthread_mutex_lock(lock);
  mac_lock_diag_tls_t *d = &mac_lock_diag_tls;
  if (!d->tid) d->tid = (int)syscall(SYS_gettid);
  d->seen_tid = atomic_load_explicit(&mac_lock_diag_owner_tid, memory_order_acquire);
  d->seen_site = atomic_load_explicit(&mac_lock_diag_owner_site, memory_order_relaxed);
  d->seen_line = atomic_load_explicit(&mac_lock_diag_owner_line, memory_order_relaxed);
  uint64_t before = mac_lock_diag_now();
  int rc = pthread_mutex_lock(lock);
  uint64_t after = mac_lock_diag_now();
  if (rc) return rc;
  d->lock = lock; d->site = site; d->line = line;
  d->acquired_ns = after; d->wait_ns = after - before;
  atomic_store_explicit(&mac_lock_diag_owner_site, site, memory_order_relaxed);
  atomic_store_explicit(&mac_lock_diag_owner_line, line, memory_order_relaxed);
  atomic_store_explicit(&mac_lock_diag_owner_tid, d->tid, memory_order_release);
  return 0;
}
int nr_mac_lock_diag_unlock(pthread_mutex_t *lock, const char *site, int line)
{
  (void)site; (void)line;
  if (!mac_lock_diag_enabled)
    return pthread_mutex_unlock(lock);
  mac_lock_diag_tls_t *d = &mac_lock_diag_tls;
  uint64_t end = mac_lock_diag_now();
  uint64_t hold = d->lock == lock ? end - d->acquired_ns : 0;
  int rc = pthread_mutex_unlock(lock);
  int expected_owner = d->tid;
  atomic_compare_exchange_strong_explicit(&mac_lock_diag_owner_tid, &expected_owner, 0,
                                         memory_order_acq_rel, memory_order_acquire);
  if (rc || d->lock != lock) return rc;
  d->lock = NULL;
  d->calls++; d->sum_wait_ns += d->wait_ns; d->sum_hold_ns += hold;
  d->waits_gt200 += d->wait_ns >= 200000;
  d->holds_gt200 += hold >= 200000;
  if (d->wait_ns > d->max_wait_ns) {
    d->max_wait_ns = d->wait_ns;
    d->max_wait_owner_tid = d->seen_tid;
    d->max_wait_owner_site = d->seen_site;
  }
  if (hold > d->max_hold_ns) {
    d->max_hold_ns = hold; d->max_hold_site = d->site; d->max_hold_line = d->line;
  }
  if (d->wait_ns >= 200000 || hold >= 200000) {
    d->slow_events++;
    if (d->slow_events <= 16 || d->slow_events % 64 == 0)
      printf("OAI_MAC_LOCK_DIAG event tid=%d site=%s:%d mono_ns=%lu wait_us=%.3f hold_us=%.3f owner_seen=%d:%s:%d slow_events=%lu\n",
             d->tid, d->site, d->line, end, d->wait_ns/1000.0, hold/1000.0,
             d->seen_tid, d->seen_site ? d->seen_site : "unknown", d->seen_line, d->slow_events);
  }
  if (d->calls % 2000 == 0) {
    printf("OAI_MAC_LOCK_DIAG window tid=%d calls=2000 wait_mean_us=%.3f hold_mean_us=%.3f wait_max_us=%.3f hold_max_us=%.3f waits_ge200=%lu holds_ge200=%lu wait_owner=%d:%s hold_site=%s:%d\n",
           d->tid, d->sum_wait_ns/2000000.0, d->sum_hold_ns/2000000.0,
           d->max_wait_ns/1000.0, d->max_hold_ns/1000.0, d->waits_gt200, d->holds_gt200,
           d->max_wait_owner_tid, d->max_wait_owner_site ? d->max_wait_owner_site : "unknown",
           d->max_hold_site ? d->max_hold_site : "unknown", d->max_hold_line);
    d->sum_wait_ns = d->sum_hold_ns = d->max_wait_ns = d->max_hold_ns = 0;
    d->waits_gt200 = d->holds_gt200 = 0;
  }
  return 0;
}
