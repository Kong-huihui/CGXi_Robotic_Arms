/* Optional metadata-only HARQ trace. This header has TU-local state: no ABI change.
 * Default off. Enabled RT path: sampled clock read + one bounded slot CAS;
 * never printf, allocation, waiting/retrying, I/O syscalls, or protocol mutation.
 */
#ifndef OAI_NR_HARQ_LINK_DIAG_H
#define OAI_NR_HARQ_LINK_DIAG_H
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <sched.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#ifndef OAI_HARQ_DIAG_SITE
#error OAI_HARQ_DIAG_SITE must identify the translation unit
#endif
#ifndef OAI_HARQ_DIAG_CPU
#error OAI_HARQ_DIAG_CPU must select a housekeeping CPU
#endif

enum {
  HQ_UE_DCI = 1, HQ_UE_CRC, HQ_UE_ACK, HQ_UE_CONFIG, HQ_UE_GEN,
  HQ_GNB_PHY, HQ_GNB_MAC, HQ_UE_DECODE_EARLY_RETURN, HQ_GNB_MAC_MISSING
};
typedef struct {
  uint64_t seq, mono_ns;
  int32_t tag, frame, slot, rnti, pid, cw, dai, bit;
  int32_t dl_frame, dl_slot, rv, ndi, crc, ready, ack, n_harq;
  int32_t mcs, prb, symbol, amp, confidence, snr10, threshold10, round;
  int32_t maxpos, corr10, next_corr10, payload, sr, initial_cs, format, k1;
  int32_t tbs_bits, segments, done_segments, iter_limit;

#ifdef OAI_HARQ_DIAG_CRC_META
  /* TU-local event extension, compiled only into the UE CRC collector. */
  int32_t dl_rb_start;
  int32_t dl_rb_count;
  int32_t dl_bwp_start;
  int32_t dl_bwp_size;
  int32_t dl_symbol_start;
  int32_t dl_symbol_count;
  int32_t dmrs_mask;
  int32_t dmrs_type;
  int32_t dmrs_cdm_groups;
  int32_t dmrs_symbol_count;
  int32_t dmrs_re_per_prb_symbol;
  int32_t dl_layers;
  int32_t dl_qm;
  int32_t ldpc_bg;
  int32_t ldpc_z;
  int32_t ldpc_k;
  int32_t ldpc_f;
  int32_t coded_g;
  int32_t cb_e;
  int32_t cb_e2;
  int32_t first_cb_e2;
  int32_t decoder_r;
  int32_t decoder_r2;
  int32_t tbslbrm;
  int32_t first_rx;
  int32_t dl_round;
  int32_t target_code_rate;
  uint32_t cb_ok_mask;
  int32_t cb_bitmap_n;
#endif
} nr_harq_link_event_t;
_Static_assert(__atomic_always_lock_free(sizeof(uint64_t), 0),
               "Diagnostic counters must not introduce hidden locks");
_Static_assert(__atomic_always_lock_free(sizeof(int), 0),
               "Diagnostic slot claims must not introduce hidden locks");

#define NR_HQ_QUEUE_SLOTS 512
typedef struct {
  int state; /* 0 free; 1 producer owns; 2 ready; 3 collector owns */
  nr_harq_link_event_t event;
} nr_hq_slot_t;

typedef struct {
  int enabled;
  uint64_t attempted, accepted, dropped, read_records;
  uint64_t output_errors, real_base_ns, mono_base_ns;
  pthread_t collector;
  nr_hq_slot_t slots[NR_HQ_QUEUE_SLOTS];
} nr_harq_link_state_t;
static nr_harq_link_state_t nr_hq_state;
/* Set before modem worker threads are created; immutable after constructor. */
static int nr_hq_sample_stride = 128;
static inline int nr_hq_parse_stride(const char *text)
{
  if (!text || !strcmp(text, "128")) return 128;
  if (!strcmp(text, "31")) return 31;
  return 0;
}

static inline uint64_t nr_hq_now(clockid_t clock_id)
{
  struct timespec t;
  if (clock_gettime(clock_id, &t) != 0)
    return 0;
  return (uint64_t)t.tv_sec * 1000000000ULL + t.tv_nsec;
}

static inline bool nr_harq_link_selected(int feedback_frame)
{
  return __builtin_expect(__atomic_load_n(&nr_hq_state.enabled, __ATOMIC_RELAXED), 0)
      && feedback_frame >= 0 && feedback_frame < 1024
      && (nr_hq_sample_stride == 128 ? !(feedback_frame & 127)
                                    : feedback_frame % nr_hq_sample_stride == 0);
}

static inline nr_harq_link_event_t nr_harq_link_event(int tag, int frame, int slot, int rnti)
{
  nr_harq_link_event_t event;
  memset(&event, 0xff, sizeof(event)); /* Unknown field is -1, never an inferred zero. */
  event.seq = 0;
  event.mono_ns = 0;
  event.tag = tag;
  event.frame = frame;
  event.slot = slot;
  event.rnti = rnti;
  return event;
}

static inline void nr_harq_link_emit(nr_harq_link_event_t *event)
{
  if (!nr_harq_link_selected(event->frame))
    return;
  event->seq = __atomic_add_fetch(&nr_hq_state.attempted, 1, __ATOMIC_RELAXED);
  nr_hq_slot_t *slot = &nr_hq_state.slots[(event->seq - 1) % NR_HQ_QUEUE_SLOTS];
  int expected = 0;
  /* One try only. No producer can overwrite a reserved, ready, or read slot. */
  if (!__atomic_compare_exchange_n(&slot->state, &expected, 1, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
    __atomic_fetch_add(&nr_hq_state.dropped, 1, __ATOMIC_RELAXED);
    return;
  }
  event->mono_ns = nr_hq_now(CLOCK_MONOTONIC_RAW);
  slot->event = *event;
  __atomic_fetch_add(&nr_hq_state.accepted, 1, __ATOMIC_RELAXED);
  __atomic_store_n(&slot->state, 2, __ATOMIC_RELEASE);
}

static inline bool nr_hq_take(int index, nr_harq_link_event_t *event)
{
  nr_hq_slot_t *slot = &nr_hq_state.slots[index];
  int expected = 2;
  if (!__atomic_compare_exchange_n(&slot->state, &expected, 3, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED))
    return false;
  *event = slot->event;
  __atomic_store_n(&slot->state, 0, __ATOMIC_RELEASE);
  return true;
}

static void nr_hq_output(const char *row, int length)
{
  if (length <= 0 || length >= 2048 || write(STDERR_FILENO, row, length) != length)
    __atomic_fetch_add(&nr_hq_state.output_errors, 1, __ATOMIC_RELAXED);
}

static void nr_hq_print_event(const nr_harq_link_event_t *e)
{
  char row[2048];
  const uint64_t wall_ns = nr_hq_state.real_base_ns + (e->mono_ns - nr_hq_state.mono_base_ns);
  int n = snprintf(row, sizeof(row),
      "HARQ_LINK site=%s seq=%"PRIu64" mono_ns=%"PRIu64" wall_ns=%"PRIu64
      " tag=%d f=%d s=%d rnti=%d pid=%d cw=%d dai=%d bit=%d dl_f=%d dl_s=%d"
      " rv=%d ndi=%d crc=%d ready=%d ack=%d n_harq=%d mcs=%d prb=%d symbol=%d amp=%d"
      " conf=%d snr10=%d threshold10=%d round=%d maxpos=%d corr10=%d next_corr10=%d"
      " payload=%d sr=%d initial_cs=%d format=%d k1=%d tbs_bits=%d segments=%d done_segments=%d"
      " iter_limit=%d",
      OAI_HARQ_DIAG_SITE, e->seq, e->mono_ns, wall_ns,
      e->tag, e->frame, e->slot, e->rnti, e->pid, e->cw, e->dai, e->bit, e->dl_frame, e->dl_slot,
      e->rv, e->ndi, e->crc, e->ready, e->ack, e->n_harq, e->mcs, e->prb, e->symbol, e->amp,
      e->confidence, e->snr10, e->threshold10, e->round, e->maxpos, e->corr10, e->next_corr10,
      e->payload, e->sr, e->initial_cs, e->format, e->k1,
      e->tbs_bits, e->segments, e->done_segments, e->iter_limit);
#ifdef OAI_HARQ_DIAG_CRC_META
  if (e->tag == HQ_UE_CRC && n > 0 && n < (int)sizeof(row)) {
    n += snprintf(row + n, sizeof(row) - n,
        " dl_rb_start=%d dl_rb_count=%d dl_bwp_start=%d dl_bwp_size=%d"
        " dl_symbol_start=%d dl_symbol_count=%d dmrs_mask=%d dmrs_type=%d"
        " dmrs_cdm_groups=%d dmrs_symbol_count=%d dmrs_re_per_prb_symbol=%d dl_layers=%d"
        " dl_qm=%d ldpc_bg=%d ldpc_z=%d ldpc_k=%d"
        " ldpc_f=%d coded_g=%d cb_e=%d cb_e2=%d"
        " first_cb_e2=%d decoder_r=%d decoder_r2=%d tbslbrm=%d"
        " first_rx=%d dl_round=%d target_code_rate=%d"
        " cb_ok_mask=%"PRIu32" cb_bitmap_n=%d",
        e->dl_rb_start, e->dl_rb_count, e->dl_bwp_start, e->dl_bwp_size,
        e->dl_symbol_start, e->dl_symbol_count, e->dmrs_mask, e->dmrs_type,
        e->dmrs_cdm_groups, e->dmrs_symbol_count, e->dmrs_re_per_prb_symbol, e->dl_layers,
        e->dl_qm, e->ldpc_bg, e->ldpc_z, e->ldpc_k,
        e->ldpc_f, e->coded_g, e->cb_e, e->cb_e2,
        e->first_cb_e2, e->decoder_r, e->decoder_r2, e->tbslbrm,
        e->first_rx, e->dl_round, e->target_code_rate,
        e->cb_ok_mask, e->cb_bitmap_n);
  }
#endif
  if (n > 0 && n < (int)sizeof(row) - 1) {
    row[n++] = '\n';
    row[n] = '\0';
  } else if (n >= (int)sizeof(row) - 1) {
    n = sizeof(row); /* Count a truncated record; never emit an unterminated line. */
  }
  nr_hq_output(row, n);
}

static void nr_hq_print_status(const char *state, int cpu, int affinity_rc, int nice_rc)
{
  char row[2048];
  int n = snprintf(row, sizeof(row),
      "HARQ_LINK_STATUS site=%s state=%s sample_stride=%d sample_offset=0 cpu=%d policy=%d affinity_rc=%d nice_rc=%d"
      " nice=%d attempted=%"PRIu64" accepted=%"PRIu64" dropped=%"PRIu64
      " read=%"PRIu64" output_errors=%"PRIu64" mono_base_ns=%"PRIu64" real_base_ns=%"PRIu64"\n",
      OAI_HARQ_DIAG_SITE, state, nr_hq_sample_stride, cpu, sched_getscheduler(0), affinity_rc, nice_rc,
      getpriority(PRIO_PROCESS, 0),
      __atomic_load_n(&nr_hq_state.attempted, __ATOMIC_RELAXED),
      __atomic_load_n(&nr_hq_state.accepted, __ATOMIC_RELAXED),
      __atomic_load_n(&nr_hq_state.dropped, __ATOMIC_RELAXED),
      __atomic_load_n(&nr_hq_state.read_records, __ATOMIC_RELAXED),
      __atomic_load_n(&nr_hq_state.output_errors, __ATOMIC_RELAXED),
      nr_hq_state.mono_base_ns, nr_hq_state.real_base_ns);
  nr_hq_output(row, n);
}

#ifndef OAI_HARQ_DIAG_UNIT_TEST
static void *nr_hq_collector(void *unused)
{
  (void)unused;
  unsigned long mask[16] = {0};
  const int cpu = OAI_HARQ_DIAG_CPU;
  mask[cpu / (8 * sizeof(unsigned long))] |= 1UL << (cpu % (8 * sizeof(unsigned long)));
  int affinity_rc = syscall(SYS_sched_setaffinity, 0, sizeof(mask), mask);
  int nice_rc = setpriority(PRIO_PROCESS, 0, 19);
  if (affinity_rc != 0 || nice_rc != 0 || sched_getscheduler(0) != SCHED_OTHER) {
    nr_hq_print_status("disabled_collector_setup_failure", cpu, affinity_rc, nice_rc);
    return NULL;
  }
  __atomic_store_n(&nr_hq_state.enabled, 1, __ATOMIC_RELEASE);
  nr_hq_print_status("ready", cpu, affinity_rc, nice_rc);
  uint64_t last_status_ns = nr_hq_now(CLOCK_MONOTONIC_RAW);
  for (;;) {
    for (int i = 0; i < NR_HQ_QUEUE_SLOTS; i++) {
      nr_harq_link_event_t event;
      if (nr_hq_take(i, &event)) {
        nr_hq_print_event(&event);
        __atomic_fetch_add(&nr_hq_state.read_records, 1, __ATOMIC_RELAXED);
      }
    }
    uint64_t now = nr_hq_now(CLOCK_MONOTONIC_RAW);
    if (now - last_status_ns >= 1000000000ULL) {
      nr_hq_print_status("running", cpu, affinity_rc, nice_rc);
      last_status_ns = now;
    }
    const struct timespec pause = {.tv_sec = 0, .tv_nsec = 250000000};
    nanosleep(&pause, NULL); /* Collector only; never executed by RT producer. */
  }
}

__attribute__((constructor)) static void nr_hq_initialize(void)
{
  const char *enabled = getenv("OAI_HARQ_LINK_DIAG");
  if (!enabled || strcmp(enabled, "1"))
    return; /* No thread, fd, clock, or allocation when disabled. */
  nr_hq_sample_stride = nr_hq_parse_stride(getenv("OAI_HARQ_LINK_STRIDE"));
  if (!nr_hq_sample_stride) {
    nr_hq_print_status("disabled_invalid_stride", OAI_HARQ_DIAG_CPU, -1, -1);
    return;
  }
  nr_hq_state.mono_base_ns = nr_hq_now(CLOCK_MONOTONIC_RAW);
  nr_hq_state.real_base_ns = nr_hq_now(CLOCK_REALTIME);
  pthread_attr_t attr;
  struct sched_param scheduling = {.sched_priority = 0};
  int rc = pthread_attr_init(&attr);
  if (rc != 0)
    return;
  rc = pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
  if (!rc) rc = pthread_attr_setschedpolicy(&attr, SCHED_OTHER);
  if (!rc) rc = pthread_attr_setschedparam(&attr, &scheduling);
  if (!rc) rc = pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
  if (!rc) rc = pthread_create(&nr_hq_state.collector, &attr, nr_hq_collector, NULL);
  pthread_attr_destroy(&attr);
  if (rc)
    nr_hq_print_status("disabled_thread_create_failure", OAI_HARQ_DIAG_CPU, -1, -1);
}
#endif
#endif
