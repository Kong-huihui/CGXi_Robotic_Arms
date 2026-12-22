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
