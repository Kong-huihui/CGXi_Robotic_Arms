/* Experimental gNB DATA-only RX->TX ownership transfer. Default off.
 * Include after vendor_rf_siso_copy.h. No data is retained by the RX path:
 * the caller must finish its ring copy before accepting a reusable mbuf. */
#ifndef VENDOR_RF_RX_MBUF_REUSE_H
#define VENDOR_RF_RX_MBUF_REUSE_H
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

static inline int dpdkrf_rx_reuse_requested(void)
{
    const char *value = getenv("DPDKRF_GNB_REUSE_RX_MBUF");
    if (!value || !*value || !strcmp(value, "0")) return 0;
    if (strcmp(value, "1"))
        rte_exit(EXIT_FAILURE, "DPDKRF_GNB_REUSE_RX_MBUF must be 0 or 1\n");
    return 1;
}

static inline int dpdkrf_rx_reuse_configure(void)
{
    const int enabled = dpdkrf_rx_reuse_requested();
    /* Nonzero copy mode is published only after existing tx=rx=1,
     * dataRate=1 and attl=0 validation; its OAI cc guards remain active. */
    if (enabled && !dpdkrf_gnb_copy_mode_get())
        rte_exit(EXIT_FAILURE, "RX mbuf reuse requires a validated gNB SISO copy mode\n");
    if (enabled)
        printf("DPDKRF_GNB_REUSE_RX_MBUF enabled DATA-only SISO rate1; CTRL uses TX pool\n");
    return enabled;
}

static inline int dpdkrf_rx_reuse_eligible(const struct rte_mbuf *mbuf,
                                          const struct rte_mempool *rx_pool)
{
    const uint32_t bytes = SAMPLE_PER_PACKAGE * 4 + 64;
    return mbuf && mbuf->pool == rx_pool && mbuf->nb_segs == 1 &&
           mbuf->next == NULL && rte_mbuf_refcnt_read(mbuf) == 1 &&
           RTE_MBUF_DIRECT(mbuf) && !RTE_MBUF_HAS_EXTBUF(mbuf) &&
           mbuf->data_off == RTE_PKTMBUF_HEADROOM &&
           mbuf->pkt_len == bytes && mbuf->data_len == bytes &&
           mbuf->buf_len >= RTE_PKTMBUF_HEADROOM + bytes;
}

/* The sole poll producer calls this once, only when enabled, on its first
 * DATA candidate before resetting or overwriting that RX mbuf. This proves
 * first-packet eligibility only; it does not claim that later fallback is0. */
static inline void dpdkrf_rx_reuse_report_first(int *reported,
                                               const struct rte_mbuf *mbuf,
                                               const struct rte_mempool *rx_pool,
                                               int eligible)
{
    if (*reported) return;
    *reported = 1;
    printf("DPDKRF_GNB_REUSE_RX_MBUF_FIRST_DATA eligible=%d pool_same=%u nb_segs=%u "
           "refcnt=%u data_off=%u pkt_len=%u data_len=%u direct=%u extbuf=%u "
           "next_null=%u buf_len=%u evidence=first_DATA_only\n",
           eligible, (unsigned)(mbuf->pool == rx_pool), (unsigned)mbuf->nb_segs,
           (unsigned)rte_mbuf_refcnt_read(mbuf), (unsigned)mbuf->data_off,
           (unsigned)mbuf->pkt_len, (unsigned)mbuf->data_len,
           (unsigned)!!RTE_MBUF_DIRECT(mbuf), (unsigned)!!RTE_MBUF_HAS_EXTBUF(mbuf),
           (unsigned)(mbuf->next == NULL), (unsigned)mbuf->buf_len);
    fflush(stdout); /* Once at startup, never on subsequent DATA packets. */
}
#endif
