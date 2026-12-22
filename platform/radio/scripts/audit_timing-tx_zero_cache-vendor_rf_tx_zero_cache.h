/* Default-off gNB SISO unused-bank payload cache. Sole poll-thread writer.
 * Private state follows the mbuf across TX completion/free/allocation; it is
 * never inferred from packet contents or uninitialized allocator memory. */
#ifndef VENDOR_RF_TX_ZERO_CACHE_H
#define VENDOR_RF_TX_ZERO_CACHE_H
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

#define DPDKRF_ZERO_PRIV_SIZE 64
#define DPDKRF_ZERO_DIRTY UINT64_C(0x4452545954583031)
#define DPDKRF_ZERO_CLEAN UINT64_C(0x434c454e54583031)

struct dpdkrf_zero_state { uint64_t state; unsigned char reserved[56]; };
_Static_assert(sizeof(struct dpdkrf_zero_state)==DPDKRF_ZERO_PRIV_SIZE,"private cache line");
static int dpdkrf_zero_enabled, dpdkrf_zero_faulted, dpdkrf_zero_first, dpdkrf_zero_first_hit;
static struct rte_mempool *dpdkrf_zero_pool;

static inline int dpdkrf_zero_configure(void)
{
    const char *v=getenv("DPDKRF_GNB_TX_ZERO_CACHE");
    dpdkrf_zero_enabled = v && !strcmp(v,"1");
    if (v && strcmp(v,"0") && strcmp(v,"1"))
        rte_exit(EXIT_FAILURE,"DPDKRF_GNB_TX_ZERO_CACHE must be 0 or 1\n");
    if (!dpdkrf_zero_enabled) return 0;
    if (!(dpdkrf_gnb_copy_mode_get() & DPDKRF_GNB_COPY_TX_ZERO))
        rte_exit(EXIT_FAILURE,"TX zero cache requires validated gNB SISO tx-zero mode\n");
    if (dpdkrf_rx_reuse_requested())
        rte_exit(EXIT_FAILURE,"TX zero cache is incompatible with RX mbuf reuse\n");
    return 1;
}

static void dpdkrf_zero_init_object(struct rte_mempool *mp, void *arg,
                                   void *object, unsigned object_index)
{
    (void)mp; (void)arg; (void)object_index;
    struct rte_mbuf *m=object;
    struct dpdkrf_zero_state *s=rte_mbuf_to_priv(m);
    memset(s,0,sizeof(*s));
    s->state=DPDKRF_ZERO_DIRTY; /* Payload is NOT initialized yet. */
}

static inline void dpdkrf_zero_initialize_pool(struct rte_mempool *pool)
{
    if (!dpdkrf_zero_enabled) return;
    if (!pool || rte_pktmbuf_priv_size(pool)!=DPDKRF_ZERO_PRIV_SIZE)
        rte_exit(EXIT_FAILURE,"TX zero cache private area mismatch\n");
    if (dpdkrf_zero_pool)
        rte_exit(EXIT_FAILURE,"TX zero cache supports exactly one initialized TX pool\n");
    if (rte_mempool_obj_iter(pool,dpdkrf_zero_init_object,NULL)!=pool->size)
        rte_exit(EXIT_FAILURE,"TX zero cache incomplete object initialization\n");
    dpdkrf_zero_pool=pool;
    printf("DPDKRF_GNB_TX_ZERO_CACHE enabled private=64 objects=%u initial=DIRTY; active/CTRL invalidate\n",pool->size);
}

/* Fallback is sticky for this process. A surprising alias/external/data_off
 * transition could invalidate a different mbuf's clean payload; disabling all
 * cached skips before the write avoids any later stale-CLEAN interpretation.
 * No atomics are needed: configuration precedes worker launch; only the sole
 * poll producer subsequently reads/writes these private globals and states. */
static inline struct dpdkrf_zero_state *dpdkrf_zero_prepare(struct rte_mbuf *m,
                                                          int is_data)
{
    if (!dpdkrf_zero_enabled || dpdkrf_zero_faulted) return NULL;
    const int own=m && m->pool==dpdkrf_zero_pool &&
                  m->priv_size==DPDKRF_ZERO_PRIV_SIZE;
    struct dpdkrf_zero_state *s=own ? rte_mbuf_to_priv(m) : NULL;
    const int eligible=own && m->nb_segs==1 && m->next==NULL &&
        rte_mbuf_refcnt_read(m)==1 && RTE_MBUF_DIRECT(m) && !RTE_MBUF_HAS_EXTBUF(m) &&
        m->data_off==RTE_PKTMBUF_HEADROOM &&
        m->buf_len>=RTE_PKTMBUF_HEADROOM+64+SAMPLE_PER_PACKAGE*4 &&
        (s->state==DPDKRF_ZERO_DIRTY || s->state==DPDKRF_ZERO_CLEAN) &&
        (dpdkrf_gnb_copy_mode_get() & DPDKRF_GNB_COPY_TX_ZERO);
    if (is_data && !dpdkrf_zero_first) {
        dpdkrf_zero_first=1;
        printf("DPDKRF_GNB_TX_ZERO_CACHE_FIRST_DATA eligible=%d pool_same=%d private=%u data_off=%u buf_len=%u evidence=first_DATA_only\n",
               eligible,own,m?(unsigned)m->priv_size:0,m?(unsigned)m->data_off:0,m?(unsigned)m->buf_len:0);
        fflush(stdout);
    }
    if (!eligible) {
        if (s) s->state=DPDKRF_ZERO_DIRTY;
        dpdkrf_zero_faulted=1;
        fprintf(stderr,"DPDKRF_GNB_TX_ZERO_CACHE fallback=sticky_original_writes reason=mbuf_guard\n");
        return NULL;
    }
    return s;
}

static inline void dpdkrf_zero_invalidate(struct dpdkrf_zero_state *s)
{
    if (s) s->state=DPDKRF_ZERO_DIRTY;
}

static inline void dpdkrf_zero_payload(struct dpdkrf_zero_state *s,void *p,unsigned bank)
{
    if (s && s->state==DPDKRF_ZERO_CLEAN && !dpdkrf_zero_first_hit) {
        /* One startup proof of a real skip, never a per-packet IQ scan. */
        const unsigned char *bytes=p;
        unsigned nonzero=0;
        for (unsigned i=0;i<SAMPLE_PER_PACKAGE*4;i++) nonzero|=bytes[i];
        if (nonzero || bank==0 || bank>7) {
            s->state=DPDKRF_ZERO_DIRTY;
            dpdkrf_zero_faulted=1;
            fprintf(stderr,"DPDKRF_GNB_TX_ZERO_CACHE fallback=sticky_original_writes reason=first_cache_hit_not_zero\n");
            s=NULL;
        } else {
            dpdkrf_zero_first_hit=1;
            printf("DPDKRF_GNB_TX_ZERO_CACHE_FIRST_CACHED_UNUSED bank=%u skipped_bytes=%u payload_all_zero=1 evidence=first_cache_hit_only\n",bank,SAMPLE_PER_PACKAGE*4);
            fflush(stdout);
        }
    }
    if (!s || s->state!=DPDKRF_ZERO_CLEAN) {
        memset(p,0,SAMPLE_PER_PACKAGE*4);
        if (s) s->state=DPDKRF_ZERO_CLEAN;
    }
}
#endif
