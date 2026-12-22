
#define _GNU_SOURCE
#define DPDKRF_QUIET_HOTPATH_DEFINE
/* gNB error-print experiment. No sequence, sample, control or return changes.
 * Error detection still executes; enabled mode counts every detected event,
 * independent of the vendor's repeatedly reset shared cntErr print budget.
 */
#ifndef VENDOR_RF_QUIET_HOTPATH_H
#define VENDOR_RF_QUIET_HOTPATH_H
#include <stdint.h>
#include <inttypes.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum dpdkrf_hot_error {
    DPDKRF_HOT_RX_SN,
    DPDKRF_HOT_RX_FRAME_TYPE,
    DPDKRF_HOT_TX_BURST_SHORT,
    DPDKRF_HOT_TX_TIMESTAMP,
    DPDKRF_HOT_TX_BOUNDS,
    DPDKRF_HOT_ERROR_COUNT
};

typedef struct {
    _Alignas(64) _Atomic uint64_t events;
    _Atomic uint64_t units;
} dpdkrf_hot_error_counter;

#ifdef DPDKRF_QUIET_HOTPATH_DEFINE
int dpdkrf_quiet_hotpath_enabled;
dpdkrf_hot_error_counter dpdkrf_hot_errors[DPDKRF_HOT_ERROR_COUNT];

/* Only normal process exit or an explicit non-hotpath control call invokes it.
 * No periodic callbacks and no new thread. SIGKILL/_exit/crashes bypass atexit.
 * Individual atomic counters are exact snapshots; workers must be stopped if
 * the caller needs a final, globally simultaneous end-of-run total.
 */
void dpdkrf_quiet_hotpath_report(void)
{
    if (!dpdkrf_quiet_hotpath_enabled) return;
    uint64_t totals[DPDKRF_HOT_ERROR_COUNT], suppressed = 0;
    for (unsigned i = 0; i < DPDKRF_HOT_ERROR_COUNT; ++i) {
        totals[i] = atomic_load_explicit(&dpdkrf_hot_errors[i].events, memory_order_relaxed);
        suppressed += totals[i] > 8 ? totals[i] - 8 : 0;
    }
    uint64_t unsent = atomic_load_explicit(&dpdkrf_hot_errors[DPDKRF_HOT_TX_BURST_SHORT].units,
                                         memory_order_relaxed);
    fprintf(stderr, "DPDKRF_QUIET_HOTPATH_SUMMARY rx_sn_events=%" PRIu64
            " rx_frame_type_events=%" PRIu64 " tx_burst_short_events=%" PRIu64
            " tx_unsent_packets=%" PRIu64 " tx_timestamp_events=%" PRIu64
            " tx_bounds_events=%" PRIu64 " suppressed_details=%" PRIu64
            " detail_limit_per_class=8 counters_are_detected_events=1\n",
            totals[DPDKRF_HOT_RX_SN], totals[DPDKRF_HOT_RX_FRAME_TYPE],
            totals[DPDKRF_HOT_TX_BURST_SHORT], unsent,
            totals[DPDKRF_HOT_TX_TIMESTAMP], totals[DPDKRF_HOT_TX_BOUNDS], suppressed);
}
#else
extern int dpdkrf_quiet_hotpath_enabled;
extern dpdkrf_hot_error_counter dpdkrf_hot_errors[DPDKRF_HOT_ERROR_COUNT];
void dpdkrf_quiet_hotpath_report(void);
#endif

/* Called once before the driver's worker starts. Off preserves legacy output. */
static inline void dpdkrf_quiet_hotpath_configure(void)
{
    static int initialized;
    if (initialized) return;
    initialized = 1;
    const char *value = getenv("DPDKRF_QUIET_HOTPATH");
    dpdkrf_quiet_hotpath_enabled = value && !strcmp(value, "1");
    if (!dpdkrf_quiet_hotpath_enabled) return;
    if (!atomic_is_lock_free(&dpdkrf_hot_errors[0].events)) {
        fprintf(stderr, "DPDKRF_QUIET_HOTPATH disabled:64-bit counters are not lock-free\n");
        dpdkrf_quiet_hotpath_enabled = 0;
        return;
    }
    for (unsigned i = 0; i < DPDKRF_HOT_ERROR_COUNT; ++i) {
        atomic_store_explicit(&dpdkrf_hot_errors[i].events, 0, memory_order_relaxed);
        atomic_store_explicit(&dpdkrf_hot_errors[i].units, 0, memory_order_relaxed);
    }
    if (atexit(dpdkrf_quiet_hotpath_report))
        fprintf(stderr, "DPDKRF_QUIET_HOTPATH atexit registration failed; explicit report remains available\n");
    printf("DPDKRF_QUIET_HOTPATH enabled=1 detail_limit_per_class=8 summary=normal_exit "
           "counting=all_detected_events legacy_cntErr_updates_preserved=1\n");
}

/* legacy_permit is evaluated at the original call site, preserving cntErr++
 * exactly once even when quiet is enabled. No printf, clock, lock, allocation,
 * or environment lookup here; atomics execute only on an existing error path.
 * units is num_tx-k for a short TX burst, zero for other error classes.
 */
static inline int dpdkrf_hot_error_allow(enum dpdkrf_hot_error category,
                                       int legacy_permit, uint64_t units)
{
    if (!dpdkrf_quiet_hotpath_enabled) return legacy_permit;
    if (units)
        atomic_fetch_add_explicit(&dpdkrf_hot_errors[category].units, units, memory_order_relaxed);
    const uint64_t old = atomic_fetch_add_explicit(&dpdkrf_hot_errors[category].events, 1,
                                                  memory_order_relaxed);
    return old < 8;
}
#endif

#include <assert.h>
#include <pthread.h>
#include <stdarg.h>

static unsigned checks, printed;
static int fake_printf(const char *format,...) { (void)format; ++printed; return 0; }
#define printf fake_printf
#define SAMPLE_PER_PACKAGE 2048
static uint64_t slot0_timestamp = 12800000;
static int g_frame_samples_num=128,g_slot_samples_num=64,gloopBackDataDelay=93;
static int32_t gDpdkBufTx[8][192];
static int64_t lastFrameIdxTx[2]={0,0},txtime_late;
static int txlate_cnt,txlate_cnt1;
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-variable"
int32_t original_writer(uint8_t **buff, int nsamps, uint64_t timestamp, int cc)
{

    uint64_t pos;
    int txaddr_offset;
    static int cnt = 0;
    int nsamps_left = 0;

    if (timestamp < slot0_timestamp)
    {
        printf("error: timestamp (%lu) < slot0_timestamp (%lu)", timestamp, slot0_timestamp);
    }

    txaddr_offset = timestamp - slot0_timestamp - gloopBackDataDelay;
    if (txaddr_offset >= g_frame_samples_num)
       txaddr_offset -= g_frame_samples_num;

    if ((txaddr_offset > g_frame_samples_num) || (txaddr_offset < 0))
    {
        printf("error: txaddr_offset %d, slot0_timestamp (%lu), timestamp (%lu)\n", txaddr_offset, slot0_timestamp, timestamp);
        return 0;
    }

    if (txaddr_offset + nsamps >= g_frame_samples_num)
    {
       nsamps_left = txaddr_offset + nsamps - g_frame_samples_num;
    }
    for (int i = 0; i < cc; i++)
    {
        memcpy(&gDpdkBufTx[i][txaddr_offset], (int32_t *)buff[i], (nsamps - nsamps_left) * 4);
    }
    if (nsamps_left > 0)
    {
        for (int i = 0; i < cc; i++)
        {
            memcpy(&gDpdkBufTx[i][0], (int32_t *)&buff[i][(nsamps - nsamps_left)*4], (nsamps_left) * 4);
        }
        //printf("tx nsamps left %d\n", nsamps_left);
    }
    txtime_late = (int64_t)timestamp - lastFrameIdxTx[0] * SAMPLE_PER_PACKAGE;
    if (getenv("DPDKRF_IQ_DIAGNOSTICS")) {
        static _Thread_local unsigned calls, late;
        static _Thread_local int64_t minimum = INT64_MAX, maximum = INT64_MIN;
        if (txtime_late < minimum) minimum = txtime_late;
        if (txtime_late > maximum) maximum = txtime_late;
        late += txtime_late < 0;
        if (++calls == 2000) {
            printf("DPDKRF_TX_MARGIN calls=%u late=%u min_samples=%ld max_samples=%ld current_samples=%ld nsamps=%d\n",
                   calls,late,minimum,maximum,txtime_late,nsamps);
            calls=late=0; minimum=INT64_MAX; maximum=INT64_MIN;
        }
    }
    if ( txtime_late < 0)
    {
        if (txlate_cnt < 8) printf("tx data is late %ld\n", txtime_late);
        txlate_cnt++;
    }
    else if ( txtime_late < g_slot_samples_num/8)
    {
        //printf("tx data is close to late %ld\n", txtime_late);
        txlate_cnt1++;
    }

    return nsamps;
}


int32_t patched_writer(uint8_t **buff, int nsamps, uint64_t timestamp, int cc)
{

    uint64_t pos;
    int txaddr_offset;
    static int cnt = 0;
    int nsamps_left = 0;

    if (timestamp < slot0_timestamp)
    {
        if (dpdkrf_hot_error_allow(DPDKRF_HOT_TX_TIMESTAMP,1,0))
            printf("error: timestamp (%lu) < slot0_timestamp (%lu)", timestamp, slot0_timestamp);
    }

    txaddr_offset = timestamp - slot0_timestamp - gloopBackDataDelay;
    if (txaddr_offset >= g_frame_samples_num)
       txaddr_offset -= g_frame_samples_num;

    if ((txaddr_offset > g_frame_samples_num) || (txaddr_offset < 0))
    {
        if (dpdkrf_hot_error_allow(DPDKRF_HOT_TX_BOUNDS,1,0))
            printf("error: txaddr_offset %d, slot0_timestamp (%lu), timestamp (%lu)\n", txaddr_offset, slot0_timestamp, timestamp);
        return 0;
    }

    if (txaddr_offset + nsamps >= g_frame_samples_num)
    {
       nsamps_left = txaddr_offset + nsamps - g_frame_samples_num;
    }
    for (int i = 0; i < cc; i++)
    {
        memcpy(&gDpdkBufTx[i][txaddr_offset], (int32_t *)buff[i], (nsamps - nsamps_left) * 4);
    }
    if (nsamps_left > 0)
    {
        for (int i = 0; i < cc; i++)
        {
            memcpy(&gDpdkBufTx[i][0], (int32_t *)&buff[i][(nsamps - nsamps_left)*4], (nsamps_left) * 4);
        }
        //printf("tx nsamps left %d\n", nsamps_left);
    }
    txtime_late = (int64_t)timestamp - lastFrameIdxTx[0] * SAMPLE_PER_PACKAGE;
    if (getenv("DPDKRF_IQ_DIAGNOSTICS")) {
        static _Thread_local unsigned calls, late;
        static _Thread_local int64_t minimum = INT64_MAX, maximum = INT64_MIN;
        if (txtime_late < minimum) minimum = txtime_late;
        if (txtime_late > maximum) maximum = txtime_late;
        late += txtime_late < 0;
        if (++calls == 2000) {
            printf("DPDKRF_TX_MARGIN calls=%u late=%u min_samples=%ld max_samples=%ld current_samples=%ld nsamps=%d\n",
                   calls,late,minimum,maximum,txtime_late,nsamps);
            calls=late=0; minimum=INT64_MAX; maximum=INT64_MIN;
        }
    }
    if ( txtime_late < 0)
    {
        if (txlate_cnt < 8) printf("tx data is late %ld\n", txtime_late);
        txlate_cnt++;
    }
    else if ( txtime_late < g_slot_samples_num/8)
    {
        //printf("tx data is close to late %ld\n", txtime_late);
        txlate_cnt1++;
    }

    return nsamps;
}


#pragma GCC diagnostic pop
#undef printf

static void reset_counts(void) {
    for(unsigned i=0;i<DPDKRF_HOT_ERROR_COUNT;i++) {
        atomic_store(&dpdkrf_hot_errors[i].events,0);
        atomic_store(&dpdkrf_hot_errors[i].units,0);
    }
}
static void *thread_errors(void *unused) {
    (void)unused;
    unsigned allowed=0;
    for(unsigned i=0;i<100000;i++)
        allowed += dpdkrf_hot_error_allow(DPDKRF_HOT_RX_SN,1,0);
    return (void *)(uintptr_t)allowed;
}
int main(int argc,char **argv) {
    int enabled=argc==1 || strcmp(argv[1],"off");
    if(enabled) setenv("DPDKRF_QUIET_HOTPATH","1",1);
    else unsetenv("DPDKRF_QUIET_HOTPATH");
    unsetenv("DPDKRF_IQ_DIAGNOSTICS");
    dpdkrf_quiet_hotpath_configure();
    assert(dpdkrf_quiet_hotpath_enabled==enabled);
    unsigned allowed[DPDKRF_HOT_ERROR_COUNT]={0};
    /* Exact legacy shared print budget:30 SN+20type+10burst per reset. */
    for(unsigned epoch=0;epoch<100;epoch++) {
        int cntErr=0;
        for(unsigned i=0;i<30;i++) allowed[0]+=dpdkrf_hot_error_allow(DPDKRF_HOT_RX_SN,(cntErr++)<40,0);
        for(unsigned i=0;i<20;i++) allowed[1]+=dpdkrf_hot_error_allow(DPDKRF_HOT_RX_FRAME_TYPE,cntErr++<40,0);
        for(unsigned i=0;i<10;i++) allowed[2]+=dpdkrf_hot_error_allow(DPDKRF_HOT_TX_BURST_SHORT,(cntErr++)<40,i+1);
        assert(cntErr==60);checks++;
    }
    assert(allowed[0]==(enabled?8:3000));
    assert(allowed[1]==(enabled?8:1000));
    assert(allowed[2]==(enabled?8:0));
    assert(atomic_load(&dpdkrf_hot_errors[0].events)==(enabled?3000U:0U));
    assert(atomic_load(&dpdkrf_hot_errors[1].events)==(enabled?2000U:0U));
    assert(atomic_load(&dpdkrf_hot_errors[2].events)==(enabled?1000U:0U));
    assert(atomic_load(&dpdkrf_hot_errors[2].units)==(enabled?5500U:0U));checks+=7;
    /* Original startup budget40 is preserved, but quiet has independent cap. */
    int cntErr=40;
    for(unsigned i=0;i<50;i++) (void)dpdkrf_hot_error_allow(DPDKRF_HOT_RX_SN,(cntErr++)<40,0);
    assert(cntErr==90);checks++;

    int32_t input[2][64];
    for(unsigned i=0;i<2;i++) for(unsigned j=0;j<64;j++) input[i][j]=(int32_t)(100*i+j);
    uint8_t *buffers[]={(uint8_t *)input[0],(uint8_t *)input[1]};
    int32_t expected[8][192];
    const int offsets[]={-1,0,1,92,93,94,93+128-10,93+128,93+256,93+257};
    for(unsigned repetition=0;repetition<20;repetition++)
    for(unsigned i=0;i<sizeof(offsets)/sizeof(offsets[0]);i++) {
        memset(gDpdkBufTx,0xa5,sizeof(gDpdkBufTx));
        printed=0;txlate_cnt=txlate_cnt1=0;
        int oldret=original_writer(buffers,15,slot0_timestamp+offsets[i],2);
        unsigned oldprints=printed;
        memcpy(expected,gDpdkBufTx,sizeof(expected));
        memset(gDpdkBufTx,0xa5,sizeof(gDpdkBufTx));
        printed=0;txlate_cnt=txlate_cnt1=0;
        int newret=patched_writer(buffers,15,slot0_timestamp+offsets[i],2);
        assert(newret==oldret);
        assert(!memcmp(gDpdkBufTx,expected,sizeof(expected)));
        if(!enabled) assert(printed==oldprints);
        checks+=enabled?2:3;
    }
    if(enabled) {
        assert(atomic_load(&dpdkrf_hot_errors[DPDKRF_HOT_TX_TIMESTAMP].events)==20);
        assert(atomic_load(&dpdkrf_hot_errors[DPDKRF_HOT_TX_BOUNDS].events)==100);
        checks+=2;
        reset_counts();
        pthread_t threads[4];unsigned total_allowed=0;
        for(unsigned i=0;i<4;i++) assert(!pthread_create(&threads[i],NULL,thread_errors,NULL));
        for(unsigned i=0;i<4;i++) {void *result;assert(!pthread_join(threads[i],&result));total_allowed+=(unsigned)(uintptr_t)result;}
        assert(total_allowed==8);
        assert(atomic_load(&dpdkrf_hot_errors[DPDKRF_HOT_RX_SN].events)==400000);checks+=2;
    }
    printf("PASS quiet hotpath: enabled=%d checks=%u, reset-budget, exact error units, writer return/IQ equivalence, concurrency\n",enabled,checks);
    return 0;
}
