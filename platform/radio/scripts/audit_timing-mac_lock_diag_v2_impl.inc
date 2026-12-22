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
  int frame, slot;
  uint64_t acquired_cpu_ns, stage_ns, stage_cpu_ns, stage_max_ns, stage_max_cpu_ns;
  uint64_t max_hold_cpu_ns, max_hold_stage_ns, max_hold_stage_cpu_ns;
  const char *stage, *stage_max_name, *max_hold_stage_name;
} mac_lock_diag_tls_t;
static _Thread_local mac_lock_diag_tls_t mac_lock_diag_tls;
static uint64_t mac_lock_diag_now(void)
{
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return (uint64_t)t.tv_sec * 1000000000ULL + t.tv_nsec;
}
static uint64_t mac_lock_diag_cpu_now(void)
{
  struct timespec t;
  clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t);
  return (uint64_t)t.tv_sec * 1000000000ULL + t.tv_nsec;
}
void nr_mac_lock_diag_context(int frame, int slot)
{
  if (!mac_lock_diag_enabled) return;
  mac_lock_diag_tls.frame = frame; mac_lock_diag_tls.slot = slot;
}
void nr_mac_lock_diag_stage(const char *next_stage)
{
  if (!mac_lock_diag_enabled) return;
  mac_lock_diag_tls_t *d = &mac_lock_diag_tls;
  if (!d->lock) return;
  uint64_t now = mac_lock_diag_now(), cpu = mac_lock_diag_cpu_now();
  uint64_t elapsed = now - d->stage_ns;
  if (elapsed > d->stage_max_ns) {
    d->stage_max_ns = elapsed; d->stage_max_cpu_ns = cpu - d->stage_cpu_ns;
    d->stage_max_name = d->stage;
  }
  d->stage = next_stage; d->stage_ns = now; d->stage_cpu_ns = cpu;
}
void nr_mac_lock_diag_init(void)
{
  const char *env = getenv("OAI_MAC_LOCK_DIAG");
  mac_lock_diag_enabled = env && strcmp(env, "1") == 0;
  if (mac_lock_diag_enabled)
    printf("OAI_MAC_LOCK_DIAG v2 enabled: wall/CPU/stages/frame.slot; logs after unlock; owner is pre-wait snapshot\n");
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
  d->acquired_cpu_ns = mac_lock_diag_cpu_now();
  d->stage_ns = after; d->stage_cpu_ns = d->acquired_cpu_ns;
  d->stage = site; d->stage_max_name = site;
  d->stage_max_ns = d->stage_max_cpu_ns = 0;
  d->frame = d->slot = -1;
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
  nr_mac_lock_diag_stage("unlock");
  uint64_t end = mac_lock_diag_now(), cpu_end = mac_lock_diag_cpu_now();
  uint64_t hold = d->lock == lock ? end - d->acquired_ns : 0;
  uint64_t cpu_hold = d->lock == lock ? cpu_end - d->acquired_cpu_ns : 0;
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
    d->max_hold_cpu_ns = cpu_hold; d->max_hold_stage_ns = d->stage_max_ns;
    d->max_hold_stage_cpu_ns = d->stage_max_cpu_ns; d->max_hold_stage_name = d->stage_max_name;
  }
  if (d->wait_ns >= 200000 || hold >= 200000) {
    d->slow_events++;
    if (d->slow_events <= 16 || d->slow_events % 64 == 0)
      printf("OAI_MAC_LOCK_DIAG event tid=%d site=%s:%d frame=%d slot=%d mono_ns=%lu wait_us=%.3f hold_us=%.3f hold_cpu_us=%.3f offcpu_us=%.3f max_stage=%s stage_us=%.3f stage_cpu_us=%.3f owner_seen=%d:%s:%d slow_events=%lu\n",
             d->tid, d->site, d->line, d->frame, d->slot, end, d->wait_ns/1000.0, hold/1000.0,
             cpu_hold/1000.0, hold > cpu_hold ? (hold-cpu_hold)/1000.0 : 0.0,
             d->stage_max_name, d->stage_max_ns/1000.0, d->stage_max_cpu_ns/1000.0,
             d->seen_tid, d->seen_site ? d->seen_site : "unknown", d->seen_line, d->slow_events);
  }
  if (d->calls % 2000 == 0) {
    printf("OAI_MAC_LOCK_DIAG window tid=%d calls=2000 wait_mean_us=%.3f hold_mean_us=%.3f wait_max_us=%.3f hold_max_us=%.3f hold_max_cpu_us=%.3f max_hold_stage=%s stage_us=%.3f stage_cpu_us=%.3f waits_ge200=%lu holds_ge200=%lu wait_owner=%d:%s hold_site=%s:%d\n",
           d->tid, d->sum_wait_ns/2000000.0, d->sum_hold_ns/2000000.0,
           d->max_wait_ns/1000.0, d->max_hold_ns/1000.0, d->max_hold_cpu_ns/1000.0,
           d->max_hold_stage_name ? d->max_hold_stage_name : "unknown",
           d->max_hold_stage_ns/1000.0, d->max_hold_stage_cpu_ns/1000.0,
           d->waits_gt200, d->holds_gt200,
           d->max_wait_owner_tid, d->max_wait_owner_site ? d->max_wait_owner_site : "unknown",
           d->max_hold_site ? d->max_hold_site : "unknown", d->max_hold_line);
    d->sum_wait_ns = d->sum_hold_ns = d->max_wait_ns = d->max_hold_ns = 0;
    d->waits_gt200 = d->holds_gt200 = 0;
  }
  return 0;
}
