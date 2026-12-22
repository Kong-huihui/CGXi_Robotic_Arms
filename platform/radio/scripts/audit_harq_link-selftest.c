#define OAI_HARQ_DIAG_SITE "SELFTEST"
#define OAI_HARQ_DIAG_CPU 6
#define OAI_HARQ_DIAG_UNIT_TEST 1
#include "nr_harq_link_diag.h"
#include <assert.h>

static void *producer(void *id)
{
  for (int i = 0; i < 2000; i++) {
    nr_harq_link_event_t e = nr_harq_link_event(HQ_UE_ACK, 128, 7, 0x1234);
    e.pid = (intptr_t)id;
    e.bit = i;
    e.ack = i & 1;
    nr_harq_link_emit(&e);
  }
  return NULL;
}

static int producers_done;
static uint64_t concurrent_count;
static unsigned char concurrent_seen[16001];
static void *consumer(void *unused)
{
  (void)unused;
  for (;;) {
    int consumed = 0;
    for (int i = 0; i < NR_HQ_QUEUE_SLOTS; i++) {
      nr_harq_link_event_t e;
      if (!nr_hq_take(i, &e)) continue;
      assert(e.seq > 0 && e.seq <= 16000 && !concurrent_seen[e.seq]);
      concurrent_seen[e.seq] = 1;
      assert(e.frame == 128 && e.slot == 7 && e.rnti == 0x1234);
      assert(e.pid >= 0 && e.pid < 8 && e.bit >= 0 && e.bit < 2000 && e.ack == (e.bit & 1));
      concurrent_count++;
      consumed++;
    }
    if (__atomic_load_n(&producers_done, __ATOMIC_ACQUIRE) && !consumed) break;
    sched_yield();
  }
  return NULL;
}

int main(void)
{
  assert(!nr_harq_link_selected(128));
  nr_harq_link_event_t off = nr_harq_link_event(HQ_UE_ACK, 128, 7, 0x1234);
  nr_harq_link_emit(&off);
  assert(nr_hq_state.attempted == 0);
  nr_hq_state.mono_base_ns = nr_hq_now(CLOCK_MONOTONIC_RAW);
  nr_hq_state.real_base_ns = nr_hq_now(CLOCK_REALTIME);
  nr_hq_state.enabled = 1;
  assert(nr_harq_link_selected(0) && nr_harq_link_selected(128) && nr_harq_link_selected(896));
  assert(!nr_harq_link_selected(1) && !nr_harq_link_selected(1024) && !nr_harq_link_selected(-1));
  pthread_t workers[8];
  for (intptr_t i = 0; i < 8; i++) assert(!pthread_create(&workers[i], NULL, producer, (void *)i));
  for (int i = 0; i < 8; i++) assert(!pthread_join(workers[i], NULL));
  assert(nr_hq_state.attempted == 16000);
  assert(nr_hq_state.accepted + nr_hq_state.dropped == 16000 && nr_hq_state.dropped > 0);
  unsigned char seen[16001] = {0};
  uint64_t count = 0;
  nr_harq_link_event_t e;
  for (int index = 0; index < NR_HQ_QUEUE_SLOTS; index++) {
    if (!nr_hq_take(index, &e)) continue;
    assert(e.seq > 0 && e.seq <= 16000 && !seen[e.seq]);
    seen[e.seq] = 1;
    assert(e.tag == HQ_UE_ACK && e.frame == 128 && e.slot == 7 && e.rnti == 0x1234);
    assert(e.pid >= 0 && e.pid < 8 && e.bit >= 0 && e.bit < 2000 && e.ack == (e.bit & 1));
    assert(e.crc == -1 && e.mono_ns >= nr_hq_state.mono_base_ns);
    count++;
  }
  assert(count == nr_hq_state.accepted && count == NR_HQ_QUEUE_SLOTS);
  const uint64_t saturated_drops = nr_hq_state.dropped;
  nr_hq_state.attempted = nr_hq_state.accepted = nr_hq_state.dropped = 0;
  pthread_t reader;
  assert(!pthread_create(&reader, NULL, consumer, NULL));
  for (intptr_t i = 0; i < 8; i++) assert(!pthread_create(&workers[i], NULL, producer, (void *)i));
  for (int i = 0; i < 8; i++) assert(!pthread_join(workers[i], NULL));
  __atomic_store_n(&producers_done, 1, __ATOMIC_RELEASE);
  assert(!pthread_join(reader, NULL));
  assert(nr_hq_state.attempted == 16000 && concurrent_count == nr_hq_state.accepted);
  assert(nr_hq_state.accepted + nr_hq_state.dropped == 16000);
  off.mono_ns = nr_hq_now(CLOCK_MONOTONIC_RAW);
  nr_hq_print_event(&off); /* Cover format and status functions under UBSAN. */
  nr_hq_print_status("test", 6, 0, 0);
  printf("{\"passed\":true,\"saturated_accepted\":%"PRIu64",\"saturated_dropped\":%"PRIu64
         ",\"concurrent_accepted\":%"PRIu64",\"concurrent_dropped\":%"PRIu64
         ",\"event_size\":%zu,\"producer_threads\":8}\n",
         count, saturated_drops, nr_hq_state.accepted, nr_hq_state.dropped, sizeof(e));
  return 0;
}
