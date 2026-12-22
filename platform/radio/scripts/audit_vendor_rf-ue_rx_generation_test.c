
#define _GNU_SOURCE
#define DPDKRF_UE_RXGEN_DEFINE
/* UE bank-0 RX generation diagnostic. No IQ sample is inspected or changed.
 * A separate version counter detects duplicate-q rewrites (no label-only ABA).
 * "fresh" means matching, stable host-ring provenance, not correct RF content.
 */
#ifndef VENDOR_RF_UE_RX_GENERATION_H
#define VENDOR_RF_UE_RX_GENERATION_H
#include <stdint.h>
#include <inttypes.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define UE_RXGEN_FRAME 1228800U
#define UE_RXGEN_PACKET 960U
#define UE_RXGEN_SLOTS (UE_RXGEN_FRAME / UE_RXGEN_PACKET)
#define UE_RXGEN_MAX_OBSERVATIONS (UE_RXGEN_SLOTS + 1U)
#define UE_RXGEN_SEQ_MAX UINT64_C(0xffffffffffff)

typedef struct {
    _Atomic uint64_t version;
    _Atomic uint64_t q_plus_one;
} ue_rxgen_tag;

typedef struct {
    uint64_t first_version, q_plus_one, last_version;
} ue_rxgen_snapshot;

typedef struct {
    uint64_t timestamp, first_q;
    unsigned count, samples;
    ue_rxgen_snapshot before[UE_RXGEN_MAX_OBSERVATIONS];
} ue_rxgen_read_window;

enum ue_rxgen_category {
    UE_RXGEN_FRESH, UE_RXGEN_MISSING, UE_RXGEN_STALE, UE_RXGEN_FUTURE,
    UE_RXGEN_WRITING, UE_RXGEN_CHANGED, UE_RXGEN_CATEGORIES
};

#ifdef DPDKRF_UE_RXGEN_DEFINE
ue_rxgen_tag ue_rxgen_tags[UE_RXGEN_SLOTS];
int ue_rxgen_enabled;
atomic_flag ue_rxgen_reader_busy = ATOMIC_FLAG_INIT;
#else
extern ue_rxgen_tag ue_rxgen_tags[UE_RXGEN_SLOTS];
extern int ue_rxgen_enabled;
extern atomic_flag ue_rxgen_reader_busy;
#endif

static inline void ue_rxgen_fail(const char *reason)
{
    fprintf(stderr, "DPDKRF_UE_RX_GENERATION incompatible: %s\n", reason);
    abort();
}

/* Before Dpdk_device_init starts its worker, after sample-rate setup. */
static inline void ue_rxgen_configure(int tx, int rx, int rate, int attl,
                                     unsigned frame, unsigned packet)
{
    static int configured;
    const char *value = getenv("DPDKRF_UE_RX_GENERATION_DIAG");
    ue_rxgen_enabled = value && !strcmp(value, "1");
    if (!ue_rxgen_enabled) return;
    if (configured++) ue_rxgen_fail("reinitialization while workers may exist");
    if (tx != 1 || rx != 1 || rate != 1 || attl != 0 ||
        frame != UE_RXGEN_FRAME || packet != UE_RXGEN_PACKET)
        ue_rxgen_fail("requires TX=RX=1, rate=1, attl=0, frame=1228800, packet=960");
    if (!atomic_is_lock_free(&ue_rxgen_tags[0].version) ||
        !atomic_is_lock_free(&ue_rxgen_tags[0].q_plus_one))
        ue_rxgen_fail("requires lock-free64-bit atomics");
    for (unsigned i = 0; i < UE_RXGEN_SLOTS; ++i) {
        atomic_store_explicit(&ue_rxgen_tags[i].version, 0, memory_order_relaxed);
        atomic_store_explicit(&ue_rxgen_tags[i].q_plus_one, 0, memory_order_relaxed);
    }
    atomic_flag_clear_explicit(&ue_rxgen_reader_busy, memory_order_relaxed);
    printf("DPDKRF_UE_RX_GENERATION enabled=1 version=1 bank=0 channel=0 "
           "physical_port_follows_exchangeFlag slots=%u tag_bytes=%zu report_reads=2000\n",
           UE_RXGEN_SLOTS, sizeof(ue_rxgen_tags));
}

/* Only the bank-0 DATA-packet path calls these hooks. The RMW before memcpy
 * prevents either compiler or CPU from moving payload writes before WRITING.
 * Exactly one producer is expected; a second writer fails rather than passing.
 */
static inline void ue_rxgen_packet_begin(uint64_t q, unsigned physical_offset,
                                       unsigned packet, unsigned slots, unsigned frame)
{
    if (!ue_rxgen_enabled) return;
    if (q > UE_RXGEN_SEQ_MAX || packet != UE_RXGEN_PACKET ||
        slots != UE_RXGEN_SLOTS || frame != UE_RXGEN_FRAME ||
        physical_offset != (q % UE_RXGEN_SLOTS) * UE_RXGEN_PACKET)
        ue_rxgen_fail("packet layout/address mismatch");
    ue_rxgen_tag *tag = &ue_rxgen_tags[q % UE_RXGEN_SLOTS];
    uint64_t old = atomic_fetch_add_explicit(&tag->version, 1, memory_order_acq_rel);
    if ((old & 1U) || old > UINT64_MAX - 2U)
        ue_rxgen_fail("concurrent producer or version overflow");
}

static inline void ue_rxgen_packet_end(uint64_t q)
{
    if (!ue_rxgen_enabled) return;
    ue_rxgen_tag *tag = &ue_rxgen_tags[q % UE_RXGEN_SLOTS];
    atomic_store_explicit(&tag->q_plus_one, q + 1U, memory_order_relaxed);
    uint64_t old = atomic_fetch_add_explicit(&tag->version, 1, memory_order_release);
    if (!(old & 1U)) ue_rxgen_fail("packet-end without packet-begin");
}

static inline ue_rxgen_snapshot ue_rxgen_take_snapshot(uint64_t q)
{
    const ue_rxgen_tag *tag = &ue_rxgen_tags[q % UE_RXGEN_SLOTS];
    ue_rxgen_snapshot s;
    s.first_version = atomic_load_explicit(&tag->version, memory_order_acquire);
    s.q_plus_one = atomic_load_explicit(&tag->q_plus_one, memory_order_acquire);
    s.last_version = atomic_load_explicit(&tag->version, memory_order_acquire);
    return s;
}

static inline enum ue_rxgen_category ue_rxgen_classify(
    uint64_t expected_q, ue_rxgen_snapshot before, ue_rxgen_snapshot after)
{
    if (before.first_version != before.last_version ||
        after.first_version != after.last_version ||
        before.last_version != after.first_version ||
        before.q_plus_one != after.q_plus_one)
        return UE_RXGEN_CHANGED;
    if (before.last_version & 1U) return UE_RXGEN_WRITING;
    if (!before.q_plus_one) return UE_RXGEN_MISSING;
    if (!before.last_version) return UE_RXGEN_CHANGED; /* impossible publication */
    if (before.q_plus_one < expected_q + 1U) return UE_RXGEN_STALE;
    if (before.q_plus_one > expected_q + 1U) return UE_RXGEN_FUTURE;
    return UE_RXGEN_FRESH;
}

/* Called after waiting for newest RX, immediately before either memcpy segment.
 * Expected q derives from absolute requested time; actual ring offset is checked
 * independently, so a reader-address bug cannot be hidden by matching tags.
 */
static inline void ue_rxgen_read_begin(ue_rxgen_read_window *w, uint64_t t,
                                      unsigned offset, unsigned samples, int cc)
{
    if (!ue_rxgen_enabled) return;
    if (cc != 1 || !samples || samples > UE_RXGEN_FRAME ||
        offset >= UE_RXGEN_FRAME || offset != t % UE_RXGEN_FRAME ||
        t > UINT64_MAX - samples ||
        (t + samples - 1U) / UE_RXGEN_PACKET > UE_RXGEN_SEQ_MAX)
        ue_rxgen_fail("actual read requires cc=1 and valid absolute ring mapping");
    if (atomic_flag_test_and_set_explicit(&ue_rxgen_reader_busy, memory_order_acquire))
        ue_rxgen_fail("concurrent OAI reader");
    w->timestamp = t;
    w->first_q = t / UE_RXGEN_PACKET;
    w->samples = samples;
    w->count = (unsigned)((t + samples - 1U) / UE_RXGEN_PACKET - w->first_q + 1U);
    if (w->count > UE_RXGEN_MAX_OBSERVATIONS) ue_rxgen_fail("read observation overflow");
    for (unsigned i = 0; i < w->count; ++i)
        w->before[i] = ue_rxgen_take_snapshot(w->first_q + i);
    /* Keep following IQ memcpy reads between the two snapshots. */
    atomic_thread_fence(memory_order_seq_cst);
}

static inline void ue_rxgen_read_end(const ue_rxgen_read_window *w)
{
    static uint64_t reads, bad_reads, observations, categories[UE_RXGEN_CATEGORIES];
    static unsigned details, category_details[UE_RXGEN_CATEGORIES];
    static const char *const names[UE_RXGEN_CATEGORIES] = {
        "fresh", "missing", "stale", "future", "writing", "changed"};
    if (!ue_rxgen_enabled) return;
    atomic_thread_fence(memory_order_seq_cst);
    unsigned bad = 0;
    for (unsigned i = 0; i < w->count; ++i) {
        const uint64_t expected = w->first_q + i;
        const ue_rxgen_snapshot before = w->before[i];
        const ue_rxgen_snapshot after = ue_rxgen_take_snapshot(expected);
        const enum ue_rxgen_category category = ue_rxgen_classify(expected, before, after);
        ++categories[category];
        if (category != UE_RXGEN_FRESH) {
            ++bad;
            /* Lifetime max8; at most2/category preserves room beyond startup. */
            if (details < 8 && category_details[category] < 2) {
                const int64_t bq = before.q_plus_one ? (int64_t)(before.q_plus_one - 1U) : -1;
                const int64_t aq = after.q_plus_one ? (int64_t)(after.q_plus_one - 1U) : -1;
                printf("DPDKRF_UE_RX_GENERATION_DETAIL category=%s read_t=%" PRIu64
                       " expected_q=%" PRIu64 " before_q=%" PRId64 " after_q=%" PRId64
                       " before_delta=%" PRId64 " after_delta=%" PRId64
                       " before_ver=%" PRIu64 "/%" PRIu64 " after_ver=%" PRIu64 "/%" PRIu64 "\n",
                       names[category], w->timestamp, expected, bq, aq,
                       bq < 0 ? INT64_MIN : bq - (int64_t)expected,
                       aq < 0 ? INT64_MIN : aq - (int64_t)expected,
                       before.first_version, before.last_version,
                       after.first_version, after.last_version);
                ++details;
                ++category_details[category];
            }
        }
    }
    ++reads;
    bad_reads += bad != 0;
    observations += w->count;
    if (reads == 2000) {
        printf("DPDKRF_UE_RX_GENERATION reads=%" PRIu64 " bad_reads=%" PRIu64
               " packet_observations=%" PRIu64 " fresh=%" PRIu64 " missing=%" PRIu64
               " stale=%" PRIu64 " future=%" PRIu64 " writing=%" PRIu64
               " changed_during_copy=%" PRIu64 " last_read_t=%" PRIu64 " nsamps=%u\n",
               reads, bad_reads, observations, categories[UE_RXGEN_FRESH],
               categories[UE_RXGEN_MISSING], categories[UE_RXGEN_STALE],
               categories[UE_RXGEN_FUTURE], categories[UE_RXGEN_WRITING],
               categories[UE_RXGEN_CHANGED], w->timestamp, w->samples);
        reads = bad_reads = observations = 0;
        memset(categories, 0, sizeof(categories));
    }
    atomic_flag_clear_explicit(&ue_rxgen_reader_busy, memory_order_release);
}
#endif

#include <assert.h>

static unsigned checks;
static ue_rxgen_read_window window;

static void reset_tags(void) {
    for(unsigned i=0;i<UE_RXGEN_SLOTS;i++) {
        atomic_store(&ue_rxgen_tags[i].version,0);
        atomic_store(&ue_rxgen_tags[i].q_plus_one,0);
    }
}
static void publish(uint64_t q) {
    ue_rxgen_packet_begin(q,(q%UE_RXGEN_SLOTS)*UE_RXGEN_PACKET,
                          UE_RXGEN_PACKET,UE_RXGEN_SLOTS,UE_RXGEN_FRAME);
    /* Actual RX memcpy would be bracketed here; this tests provenance only. */
    ue_rxgen_packet_end(q);
}
static void expect(uint64_t q,ue_rxgen_snapshot before,enum ue_rxgen_category category) {
    assert(ue_rxgen_classify(q,before,ue_rxgen_take_snapshot(q))==category);
    checks++;
}
int main(int argc,char **argv) {
    if(argc>1) {
        setenv("DPDKRF_UE_RX_GENERATION_DIAG","1",1);
        if(!strcmp(argv[1],"badchannels")) ue_rxgen_configure(1,2,1,0,UE_RXGEN_FRAME,960);
        else if(!strcmp(argv[1],"badrate")) ue_rxgen_configure(1,1,2,0,UE_RXGEN_FRAME,960);
        else {
            ue_rxgen_configure(1,1,1,0,UE_RXGEN_FRAME,960);
            if(!strcmp(argv[1],"badcc")) ue_rxgen_read_begin(&window,0,0,960,2);
            else if(!strcmp(argv[1],"badmapping")) ue_rxgen_read_begin(&window,0,1,960,1);
            else if(!strcmp(argv[1],"badpacket")) ue_rxgen_packet_begin(1,0,960,1280,UE_RXGEN_FRAME);
            else if(!strcmp(argv[1],"doubleproducer")) {
                ue_rxgen_packet_begin(1,960,960,1280,UE_RXGEN_FRAME);
                ue_rxgen_packet_begin(1,960,960,1280,UE_RXGEN_FRAME);
            } else abort();
        }
        return 99;
    }
    unsetenv("DPDKRF_UE_RX_GENERATION_DIAG");
    ue_rxgen_configure(8,8,99,99,1,1);
    assert(!ue_rxgen_enabled);
    ue_rxgen_packet_begin(UINT64_MAX,99,99,99,99);
    ue_rxgen_packet_end(UINT64_MAX);
    ue_rxgen_read_begin(NULL,UINT64_MAX,99,99,99);
    ue_rxgen_read_end(NULL);
    checks++;
    setenv("DPDKRF_UE_RX_GENERATION_DIAG","1",1);
    ue_rxgen_configure(1,1,1,0,UE_RXGEN_FRAME,UE_RXGEN_PACKET);
    uint64_t q=UINT64_C(4000000000100);
    ue_rxgen_snapshot before=ue_rxgen_take_snapshot(q);
    expect(q,before,UE_RXGEN_MISSING);
    publish(q);
    before=ue_rxgen_take_snapshot(q);
    expect(q,before,UE_RXGEN_FRESH);
    publish(q); /* Same absolute q again: version must catch label ABA. */
    expect(q,before,UE_RXGEN_CHANGED);
    before=ue_rxgen_take_snapshot(q);
    expect(q+UE_RXGEN_SLOTS,before,UE_RXGEN_STALE);
    expect(q-UE_RXGEN_SLOTS,before,UE_RXGEN_FUTURE);
    ue_rxgen_packet_begin(q,(q%UE_RXGEN_SLOTS)*960,960,1280,UE_RXGEN_FRAME);
    expect(q,before,UE_RXGEN_CHANGED);
    before=ue_rxgen_take_snapshot(q);
    expect(q,before,UE_RXGEN_WRITING);
    ue_rxgen_packet_end(q);
    expect(q,before,UE_RXGEN_CHANGED);
    before=ue_rxgen_take_snapshot(q);
    ue_rxgen_snapshot torn=before;
    torn.first_version-=2;
    expect(q,torn,UE_RXGEN_CHANGED);

    const unsigned offsets[]={0,1,239,959,960,61439,61440,UE_RXGEN_FRAME-961,
                              UE_RXGEN_FRAME-960,UE_RXGEN_FRAME-1};
    const unsigned sizes[]={1,239,959,960,961,61440,61443,UE_RXGEN_FRAME};
    const uint64_t frames[]={0,1,2965600,UINT64_C(200000000000)};
    for(unsigned f=0;f<sizeof(frames)/sizeof(frames[0]);f++)
    for(unsigned o=0;o<sizeof(offsets)/sizeof(offsets[0]);o++)
    for(unsigned n=0;n<sizeof(sizes)/sizeof(sizes[0]);n++) {
        reset_tags();
        uint64_t t=frames[f]*UE_RXGEN_FRAME+offsets[o];
        uint64_t first=t/960,last=(t+sizes[n]-1)/960;
        for(uint64_t packet=first;packet<=last;packet++) publish(packet);
        ue_rxgen_read_begin(&window,t,offsets[o],sizes[n],1);
        assert(window.count==last-first+1);
        assert(window.count<=UE_RXGEN_MAX_OBSERVATIONS);
        for(unsigned i=0;i<window.count;i++) {
            uint64_t expected=first+i;
            enum ue_rxgen_category want=(window.count==UE_RXGEN_MAX_OBSERVATIONS && i==0)
                                        ? UE_RXGEN_FUTURE : UE_RXGEN_FRESH;
            expect(expected,window.before[i],want);
        }
        ue_rxgen_read_end(&window);
        checks++;
    }
    /* Exercise reporting and the detail lifetime cap with a persistent gap. */
    reset_tags();
    for(unsigned i=0;i<2000;i++) {
        ue_rxgen_read_begin(&window,0,0,1,1);
        ue_rxgen_read_end(&window);
    }
    printf("PASS UE RX provenance: %u checks; duplicate ABA, writing, wrap, large q, full-frame overlap, default off\n",checks);
    return 0;
}
