/* Standalone tests use the actual cached AM implementation, list helpers,
 * serializers, receiver and STATUS codec. Only logging/time-average are stubbed.
 * Never opens a socket or uses RF. AM_SOURCE selected by include search path.
 */
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "nr_rlc_entity_am.c"

static int delivered, acknowledged, max_retx, enabled;
static void delivery(void *u, nr_rlc_entity_t *e, char *b, int n)
{
  (void)u; (void)e;
  assert(n > 0);
  for (int i = 1; i < n; i++) assert(b[i] == b[0]);
  delivered++;
}
static void ack(void *u, nr_rlc_entity_t *e, int id)
{ (void)u; (void)e; (void)id; acknowledged++; }
static void failure(void *u, nr_rlc_entity_t *e)
{ (void)u; (void)e; max_retx++; }

static nr_rlc_entity_am_t *make_entity(int bits, int base)
{
  nr_rlc_entity_t *e = new_nr_rlc_entity_am(1000000, 1000000,
      delivery, NULL, ack, NULL, failure, NULL, 45, 15, 15, -1, -1, 32, bits);
  nr_rlc_entity_am_t *a = (void *)e;
  a->tx_next = a->tx_next_ack = base;
  a->rx_next = a->rx_highest_status = a->rx_next_highest = base;
  nr_rlc_rx_manager_set_start(a->rx, base);
  e->set_time(e, 1);
  return a;
}

static int list_count(nr_rlc_sdu_segment_t *p)
{ int n = 0; for (; p; p = p->next) { assert(++n < 100000); } return n; }
static int list_bytes(nr_rlc_entity_am_t *a, nr_rlc_sdu_segment_t *p)
{ int n = 0; for (; p; p = p->next) n += compute_pdu_header_size(a, p) + p->size; return n; }
static void validate(nr_rlc_entity_am_t *a)
{
  nr_rlc_sdu_segment_t *last = NULL;
  for (nr_rlc_sdu_segment_t *p = a->wait_list; p; p = p->next) {
    if (last) assert(sn_compare_tx(a, last->sdu->sn, p->sdu->sn) < 0 ||
        (last->sdu->sn == p->sdu->sn && last->so < p->so));
    for (nr_rlc_sdu_segment_t *r = a->retransmit_list; r; r = r->next) assert(p != r);
    last = p;
  }
  assert(a->wait_end == last);
  last = NULL;
  for (nr_rlc_sdu_segment_t *p = a->retransmit_list; p; p = p->next) {
    if (last) assert(sn_compare_tx(a, last->sdu->sn, p->sdu->sn) < 0 ||
        (last->sdu->sn == p->sdu->sn && last->so < p->so));
    last = p;
  }
  assert(a->common.bstatus.retx_size == list_bytes(a, a->retransmit_list));
}
static void enqueue(nr_rlc_entity_am_t *a, int count, int payload)
{
  char b[16000];
  assert(payload <= sizeof(b));
  for (int k = 0; k < count; k++) {
    memset(b, k % 127, payload);
    a->common.recv_sdu(&a->common, b, payload, k);
  }
}
static int submit_all(nr_rlc_entity_am_t *a, int grant)
{
  char b[16004]; int n, total = 0;
  while ((n = a->common.generate_pdu(&a->common, b, grant)) > 0) {
    assert(n <= grant); total++;
  }
  validate(a);
  return total;
}

static void list_fixture(int bits, int base, int groups, int grant)
{
  nr_rlc_entity_am_t *a = make_entity(bits, base);
  enqueue(a, groups, 117);
  submit_all(a, grant);
  assert(a->tx_list == NULL && a->retransmit_list == NULL);
  int expected = (base + (enabled ? groups - 1 : 0)) % a->sn_modulus;
  nr_rlc_sdu_segment_t *original[10000]; int n = 0, moved = 0, bytes = 0;
  nr_rlc_sdu_t *shared = NULL;
  for (nr_rlc_sdu_segment_t *p = a->wait_list; p; p = p->next) {
    original[n++] = p;
    if (p->sdu->sn == expected) { moved++; bytes += compute_pdu_header_size(a, p) + p->size; shared = p->sdu; }
  }
  assert(shared && moved);
  int refs = shared->ref_count, frees = shared->free_count;
  shared->retx_count = a->max_retx_threshold - 1;
  max_retx = 0;
  a->common.set_time(&a->common, 46); /* exact boundary is not expired */
  assert(a->retransmit_list == NULL);
  a->common.set_time(&a->common, 47);
  assert(max_retx == 1 && shared->retx_count == a->max_retx_threshold);
  assert(shared->ref_count == refs && shared->free_count == frees);
  assert(list_count(a->retransmit_list) == moved && list_count(a->wait_list) == n - moved);
  assert(a->common.bstatus.retx_size == bytes);
  for (int i = 0; i < n; i++) {
    int seen = 0;
    for (nr_rlc_sdu_segment_t *p = a->wait_list; p; p = p->next) seen += p == original[i];
    for (nr_rlc_sdu_segment_t *p = a->retransmit_list; p; p = p->next) seen += p == original[i];
    assert(seen == 1);
  }
  validate(a);
  char b[9];
  assert(a->common.generate_pdu(&a->common, b, sizeof(b)) > 0); /* force resegmentation */
  assert((b[0] & 0x40) != 0 && a->force_poll == 0);
  assert(a->poll_sn == (base + groups - 1) % a->sn_modulus);
  assert(a->t_poll_retransmit_start == 47);
  validate(a);
  submit_all(a, 80);
  a->common.delete_entity(&a->common);
}

static void eligibility_fixture(void)
{
  nr_rlc_entity_am_t *a = make_entity(18, 0);
  enqueue(a, 2, 30);
  char b[64];
  assert(a->common.generate_pdu(&a->common, b, sizeof(b)) > 0);
  assert(a->wait_list && a->tx_list);
  a->t_poll_retransmit_start = 1;
  a->common.set_time(&a->common, 47);
  assert(a->force_poll == 1 && a->retransmit_list == NULL && list_count(a->wait_list) == 1);
  assert(a->common.generate_pdu(&a->common, b, sizeof(b)) > 0 && (b[0] & 0x40));
  a->common.delete_entity(&a->common);

  if (enabled) {
    /* Empty wait, stalled window, existing retx: default source has an unsafe
     * NULL dereference here; opt-in must leave existing ownership untouched. */
    a = make_entity(18, 0);
    enqueue(a, 1, 30); submit_all(a, 100);
    a->retransmit_list = a->wait_list;
    a->wait_list = a->wait_end = NULL;
    a->common.bstatus.retx_size = list_bytes(a, a->retransmit_list);
    a->tx_next = a->window_size;
    a->common.set_time(&a->common, 47);
    assert(a->force_poll && a->t_poll_retransmit_start == 0);
    assert(a->wait_list == NULL && list_count(a->retransmit_list) == 1);
    validate(a);
    assert(a->common.generate_pdu(&a->common, b, sizeof(b)) > 0 && (b[0] & 0x40));
    validate(a); a->common.delete_entity(&a->common);

    a = make_entity(12, 0);
    a->t_poll_retransmit_start = 1;
    a->common.set_time(&a->common, 47);
    assert(a->force_poll && !a->wait_list && !a->retransmit_list);
    a->common.delete_entity(&a->common);
  }
}

static void partial_retx_fixture(void)
{
  nr_rlc_entity_am_t *a = make_entity(12, 4094);
  enqueue(a, 3, 100); submit_all(a, 40);
  /* Highest SN 0 already has its first segment in retx; the remainder waits.
   * TX window stalling permits timeout selection despite nonempty retx. */
  nr_rlc_sdu_segment_t *prev = NULL, *p = a->wait_list;
  while (p->sdu->sn != 0) { prev = p; p = p->next; }
  assert(prev && p->next && p->next->sdu->sn == 0);
  prev->next = p->next; p->next = NULL;
  a->retransmit_list = p;
  a->common.bstatus.retx_size = list_bytes(a, p);
  a->tx_next = (a->tx_next_ack + a->window_size) % a->sn_modulus;
  int before = list_count(a->wait_list) + list_count(a->retransmit_list);
  a->common.set_time(&a->common, 47);
  validate(a);
  assert(list_count(a->wait_list) + list_count(a->retransmit_list) == before);
  if (enabled) assert(list_count(a->retransmit_list) == 3);
  char b[10];
  assert(a->common.generate_pdu(&a->common, b, sizeof(b)) > 0 && (b[0] & 0x40));
  validate(a); a->common.delete_entity(&a->common);
}

static void tail_loss(int bits, int base, int tail, int grant)
{
  nr_rlc_entity_am_t *tx = make_entity(bits, base), *rx = make_entity(bits, base);
  int prefix = 20, total = prefix + tail;
  delivered = acknowledged = max_retx = 0;
  enqueue(tx, total, 1500);
  char b[20000]; int n, initial_pdus = 0;
  while ((n = tx->common.generate_pdu(&tx->common, b, grant)) > 0) {
    nr_rlc_pdu_decoder_t decoder;
    nr_rlc_pdu_decoder_init(&decoder, b, n);
    nr_rlc_pdu_decoder_get_bits(&decoder, bits == 18 ? 6 : 4);
    int sn = nr_rlc_pdu_decoder_get_bits(&decoder, bits);
    if ((sn - base + tx->sn_modulus) % tx->sn_modulus < prefix)
      rx->common.recv_pdu(&rx->common, b, n);
    initial_pdus++;
  }
  assert(delivered == prefix && tx->tx_list == NULL && tx->retransmit_list == NULL);
  int polls = 0, data = 0, statuses = 0, first = -1;
  uint64_t done = 0;
  for (uint64_t t = 2; t < 100000; t++) {
    tx->common.set_time(&tx->common, t); rx->common.set_time(&rx->common, t);
    /* Finite grant budget per millisecond, no network delay beyond scheduling.
     * This is a controlled state-machine test, not a TCP or RF emulator. */
    for (int budget = 0; budget < 16 && (n = tx->common.generate_pdu(&tx->common, b, grant)) > 0; budget++) {
      if (first == -1) first = t;
      polls += (b[0] & 0x40) != 0; data++;
      rx->common.recv_pdu(&rx->common, b, n);
    }
    while ((n = rx->common.generate_pdu(&rx->common, b, sizeof(b))) > 0) {
      statuses++; tx->common.recv_pdu(&tx->common, b, n);
    }
    validate(tx);
    if (delivered == total && tx->wait_list == NULL && tx->retransmit_list == NULL) { done = t; break; }
  }
  assert(done > 0 && acknowledged == total && max_retx == 0);
  printf("{\"test\":\"tail_loss\",\"enabled\":%d,\"sn_bits\":%d,\"base\":%d,\"tail_sdus\":%d,\"grant\":%d,\"initial_pdus\":%d,\"first_recovery_ms\":%d,\"completed_ms\":%llu,\"recovery_pdus\":%d,\"polls\":%d,\"status_pdus\":%d,\"delivered\":%d,\"acknowledged\":%d}\n",
    enabled, bits, base, tail, grant, initial_pdus, first, (unsigned long long)done, data, polls, statuses, delivered, acknowledged);
  tx->common.delete_entity(&tx->common); rx->common.delete_entity(&rx->common);
}

int main(void)
{
  const char *flag = getenv("OAI_RLC_POLL_HIGHEST_SN");
#ifdef CANDIDATE
  enabled = flag && strcmp(flag, "1") == 0;
#else
  enabled = 0; (void)flag;
#endif
  int tests = 0;
  for (int bits = 12; bits <= 18; bits += 6) {
    for (int k = 0; k < 200; k++) {
      int modulus = 1 << bits;
      int base = k % 2 ? modulus - 1 - k % 20 : k * 73 % modulus;
      list_fixture(bits, base, 1 + k % 13, 7 + k % 110); tests++;
    }
  }
  eligibility_fixture(); partial_retx_fixture(); tests += 2;
  printf("{\"test\":\"state_fixtures\",\"enabled\":%d,\"cases\":%d,\"passed\":true}\n", enabled, tests);
  tail_loss(18, 0, 400, 1600);
  tail_loss(18, (1 << 18) - 30, 400, 600);
  tail_loss(12, 4080, 40, 1600);
  return 0;
}
