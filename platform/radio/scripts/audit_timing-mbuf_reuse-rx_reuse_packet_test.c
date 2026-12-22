
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define SAMPLE_PER_PACKAGE 2048
#define PHY_PACKEGE_HEADER_LEN 64
#define FRAME_TYPE_DATA 0x11111111
#define FRAME_TYPE_CTRL 0x22222222
#define DPDKRF_GNB_COPY_TX_ZERO 2
#define RTE_PKTMBUF_HEADROOM 128
#define EXT_ATTACHED_MBUF (UINT64_C(1)<<61)
#define IND_ATTACHED_MBUF (UINT64_C(1)<<62)
#define RTE_MBUF_DIRECT(m) (!((m)->ol_flags & IND_ATTACHED_MBUF))
#define RTE_MBUF_HAS_EXTBUF(m) (!!((m)->ol_flags & EXT_ATTACHED_MBUF))
#define rte_memcpy memcpy
#define rte_pktmbuf_mtod(m,t) ((t)((m)->storage+(m)->data_off))
#define rte_exit(code,...) do { fprintf(stderr,__VA_ARGS__);exit(code); } while(0)
struct rte_mempool { int id; };
struct rte_mbuf {
 struct rte_mempool *pool; struct rte_mbuf *next;
 uint16_t nb_segs,refcnt,data_off,data_len,buf_len,port,vlan_tci,vlan_tci_outer;
 uint32_t pkt_len,packet_type; uint64_t ol_flags,tx_offload;
 unsigned char storage[9874]; int mock_owner;
};
static unsigned copy_mode=1,control_size=512;
static unsigned dpdkrf_gnb_copy_mode_get(void) { return copy_mode; }
static unsigned rte_mbuf_refcnt_read(const struct rte_mbuf *m) { return m->refcnt; }
static void rte_pktmbuf_reset(struct rte_mbuf *m) {
 m->next=NULL;m->pkt_len=0;m->tx_offload=0;m->vlan_tci=0;m->vlan_tci_outer=0;
 m->nb_segs=1;m->port=UINT16_MAX;m->ol_flags&=EXT_ATTACHED_MBUF;
 m->packet_type=0;m->data_off=RTE_PKTMBUF_HEADROOM;m->data_len=0;
}
static struct rte_mbuf *rte_pktmbuf_alloc(struct rte_mempool *pool) {
 struct rte_mbuf *m=calloc(1,sizeof(*m));assert(m);
 m->pool=pool;m->buf_len=sizeof(m->storage);m->refcnt=1;m->mock_owner=pool->id==1?1:2;rte_pktmbuf_reset(m);return m;
}
unsigned dpdk_control_message_size(void) { return control_size; }
void dpdk_debug_tx_control(const void *p) { (void)p; }
#include "vendor_rf_rx_mbuf_reuse.h"
struct ST_DEV_CFG
{
	int enable;

	int nPackPerFrame;

	int32_t *rxBuf[8];
	int32_t *txBuf[8];

	struct rte_mempool *tx_mp;
	struct rte_mempool *rx_mp;
};

struct ST_DEV_CFG gDevCfg[2];
int64_t lastFrameIdxRx[2] __attribute__((aligned(64))) = {-2, -2};   /* 最近收到的超包号(rxSeqN>>3), 供上层取样本位置 */
int64_t lastFrameIdxTx[2] __attribute__((aligned(64))) = {-2, -2};
int64_t lastSeqRx[2] __attribute__((aligned(64))) = {-2, -2};        /* 最近收到的原始SN(每包+1), 用于连续性/丢包校验 */
static uint64_t packageHead[8] = {0x1100ffeeddccbbaa,
								  0x2000450008554422,
								  0x971140004000001c,
								  0xc06601a8c00a0110,
								  0x108202e16d204,
								  0,
								  0x00000102,
								  0xaaaaaaaa11111111};
static struct rte_mbuf *baseline_pack(struct ST_DEV_CFG *host, int32_t **buf, int ctrlFlag, uint64_t seqN)
{
	struct rte_mbuf *mbuf = rte_pktmbuf_alloc(host->tx_mp);
	if (!mbuf)
	{
		rte_exit(EXIT_FAILURE, "rte_pktmbuf_alloc 364\n");
	}

	mbuf->pkt_len = SAMPLE_PER_PACKAGE * 4 + PHY_PACKEGE_HEADER_LEN;
	mbuf->data_len = mbuf->pkt_len;

	uint8_t *pktdata = rte_pktmbuf_mtod(mbuf, uint8_t *);
	rte_memcpy(pktdata, packageHead, 64);

	uint32_t *pCtrl = (uint32_t *)(pktdata + 56);
	uint64_t *pSn = (uint64_t *)(pktdata + 40);
	uint32_t *pAntIdx = (uint32_t *)(pktdata + 36);
	uint8_t *pData = pktdata + 64;

	int ant = (seqN & 7);
	*pSn = seqN;
	*pAntIdx = ((ant + 1) << 16) | 0x0820;
	if (ctrlFlag == 0)
	{
		*pCtrl = FRAME_TYPE_DATA;
        if ((dpdkrf_gnb_copy_mode_get() & DPDKRF_GNB_COPY_TX_ZERO) && ant!=0)
            memset(pData,0,SAMPLE_PER_PACKAGE * 4); /* Every reused mbuf explicitly zeroed. */
        else
		rte_memcpy(pData, buf[0], SAMPLE_PER_PACKAGE * 4);
	}
	else
	{
		*pCtrl = FRAME_TYPE_CTRL;
        /* Control messages are smaller than an IQ packet; never read beyond
         * the message into later queue entries or unrelated process memory. */
        extern unsigned dpdk_control_message_size(void);
        unsigned control_size = dpdk_control_message_size();
        if (control_size > SAMPLE_PER_PACKAGE * 4) rte_exit(EXIT_FAILURE, "Control message too large\n");
        memset(pData, 0, SAMPLE_PER_PACKAGE * 4);
        rte_memcpy(pData, buf[0], control_size);
        if (getenv("DPDKRF_PACKET_DIAGNOSTICS")) {
            extern void dpdk_debug_tx_control(const void *);
            dpdk_debug_tx_control(pData);
        }

		// printf("sned ctrl frame %x, %x\r\n", *buf[0], *(buf[0] + 1));
	}
	return mbuf;
}
static struct rte_mbuf *reuse_pack(struct ST_DEV_CFG *host, int32_t **buf, int ctrlFlag, uint64_t seqN, struct rte_mbuf *reuse)
{
	struct rte_mbuf *mbuf = reuse ? reuse : rte_pktmbuf_alloc(host->tx_mp);
    if (reuse) rte_pktmbuf_reset(mbuf); /* Clear RX/offload metadata; preserve RX pool ownership. */
	if (!mbuf)
	{
		rte_exit(EXIT_FAILURE, "rte_pktmbuf_alloc 364\n");
	}

	mbuf->pkt_len = SAMPLE_PER_PACKAGE * 4 + PHY_PACKEGE_HEADER_LEN;
	mbuf->data_len = mbuf->pkt_len;

	uint8_t *pktdata = rte_pktmbuf_mtod(mbuf, uint8_t *);
	rte_memcpy(pktdata, packageHead, 64);

	uint32_t *pCtrl = (uint32_t *)(pktdata + 56);
	uint64_t *pSn = (uint64_t *)(pktdata + 40);
	uint32_t *pAntIdx = (uint32_t *)(pktdata + 36);
	uint8_t *pData = pktdata + 64;

	int ant = (seqN & 7);
	*pSn = seqN;
	*pAntIdx = ((ant + 1) << 16) | 0x0820;
	if (ctrlFlag == 0)
	{
		*pCtrl = FRAME_TYPE_DATA;
        if ((dpdkrf_gnb_copy_mode_get() & DPDKRF_GNB_COPY_TX_ZERO) && ant!=0)
            memset(pData,0,SAMPLE_PER_PACKAGE * 4); /* Every reused mbuf explicitly zeroed. */
        else
		rte_memcpy(pData, buf[0], SAMPLE_PER_PACKAGE * 4);
	}
	else
	{
		*pCtrl = FRAME_TYPE_CTRL;
        /* Control messages are smaller than an IQ packet; never read beyond
         * the message into later queue entries or unrelated process memory. */
        extern unsigned dpdk_control_message_size(void);
        unsigned control_size = dpdk_control_message_size();
        if (control_size > SAMPLE_PER_PACKAGE * 4) rte_exit(EXIT_FAILURE, "Control message too large\n");
        memset(pData, 0, SAMPLE_PER_PACKAGE * 4);
        rte_memcpy(pData, buf[0], control_size);
        if (getenv("DPDKRF_PACKET_DIAGNOSTICS")) {
            extern void dpdk_debug_tx_control(const void *);
            dpdk_debug_tx_control(pData);
        }

		// printf("sned ctrl frame %x, %x\r\n", *buf[0], *(buf[0] + 1));
	}
	return mbuf;
}

static void guard_cases(struct rte_mbuf *m,struct rte_mempool *rx,struct rte_mempool *tx) {
 struct rte_mbuf b=*m;
 assert(dpdkrf_rx_reuse_eligible(&b,rx));
 b.refcnt=2;assert(!dpdkrf_rx_reuse_eligible(&b,rx));b=*m;
 b.next=m;assert(!dpdkrf_rx_reuse_eligible(&b,rx));b=*m;
 b.nb_segs=2;assert(!dpdkrf_rx_reuse_eligible(&b,rx));b=*m;
 b.pool=tx;assert(!dpdkrf_rx_reuse_eligible(&b,rx));b=*m;
 b.ol_flags|=EXT_ATTACHED_MBUF;assert(!dpdkrf_rx_reuse_eligible(&b,rx));b=*m;
 b.ol_flags|=IND_ATTACHED_MBUF;assert(!dpdkrf_rx_reuse_eligible(&b,rx));b=*m;
 b.data_off=64;assert(!dpdkrf_rx_reuse_eligible(&b,rx));b=*m;
 b.pkt_len--;assert(!dpdkrf_rx_reuse_eligible(&b,rx));b=*m;
 b.data_len--;assert(!dpdkrf_rx_reuse_eligible(&b,rx));b=*m;
 b.buf_len=8256;assert(!dpdkrf_rx_reuse_eligible(&b,rx));
 assert(!dpdkrf_rx_reuse_eligible(NULL,rx));
}
static unsigned return_rx,return_tx;
static void owner_free(struct rte_mbuf *m,int owner) {
 assert(m->mock_owner==owner&&m->refcnt==1);
 if(m->pool->id==1)return_rx++;else {assert(m->pool->id==2);return_tx++;}
 m->mock_owner=4;free(m);
}
static unsigned ownership_cases(struct ST_DEV_CFG *host,int32_t **buffers) {
 const unsigned counts[]={1,8,16,64};unsigned cases=0;copy_mode=3;
 for(unsigned c=0;c<4;c++)for(unsigned enabled=0;enabled<2;enabled++)
 for(unsigned control_only=0;control_only<2;control_only++)
 for(unsigned eligibility=0;eligibility<3;eligibility++)
 for(unsigned accepted=0;accepted<counts[c]+2;accepted++) {
  struct rte_mbuf *txv[65];unsigned tx_n=0,new_tx=0;return_rx=return_tx=0;
  for(unsigned i=0;i<counts[c];i++) {
   struct rte_mbuf *rx=rte_pktmbuf_alloc(host->rx_mp);
   rx->pkt_len=rx->data_len=8256;
   memset(rx->storage,0x5c,sizeof(rx->storage));
   if(eligibility==2 || (eligibility==1 && i%3==0))rx->data_off=64;
   int transferred=0;
   if(i%17!=16 && !control_only) {
    unsigned char ring_copy[8192];memcpy(ring_copy,rte_pktmbuf_mtod(rx,unsigned char *)+64,8192);
    struct rte_mbuf *candidate=enabled && dpdkrf_rx_reuse_eligible(rx,host->rx_mp)?rx:NULL;
    txv[tx_n]=reuse_pack(host,buffers,0,i+64,candidate);
    txv[tx_n++]->mock_owner=2;
    transferred=candidate!=NULL;
    if(!candidate)new_tx++;
    for(unsigned j=0;j<8192;j++)assert(ring_copy[j]==0x5c);
   }
   if(!transferred)owner_free(rx,1);
  }
  txv[tx_n++]=reuse_pack(host,buffers,1,0,NULL);new_tx++;
  unsigned taken=accepted<tx_n?accepted:tx_n;
  for(unsigned i=0;i<taken;i++){assert(txv[i]->mock_owner==2);txv[i]->mock_owner=3;}
  for(unsigned i=taken;i<tx_n;i++)owner_free(txv[i],2);
  for(unsigned i=0;i<taken;i++)owner_free(txv[i],3);
  assert(return_rx==counts[c]&&return_tx==new_tx);cases++;
 }
 return cases;
}
int main(void) {
 struct rte_mempool rx={1},tx={2};
 struct ST_DEV_CFG host={.rx_mp=&rx,.tx_mp=&tx};
 int32_t iq[2048],*buffers[]={iq};unsigned cases=0;uint32_t seed=20261114;
 for(copy_mode=1;copy_mode<=3;copy_mode++) {
  for(unsigned i=0;i<1024;i++) {
   for(unsigned j=0;j<2048;j++){seed=seed*1664525u+1013904223u;iq[j]=(int32_t)seed;}
   uint64_t seq=i<8?i:((UINT64_C(1)<<48)-4+i);
   struct rte_mbuf *m=rte_pktmbuf_alloc(&rx);
   memset(m->storage,0x6d,sizeof(m->storage));m->pkt_len=m->data_len=8256;
   m->ol_flags=0x0ff0;m->packet_type=123;m->tx_offload=999;m->port=0;
   if(i==0)guard_cases(m,&rx,&tx);
   unsigned char rx_copy[8192];memcpy(rx_copy,m->storage+192,8192);
   struct rte_mbuf *oracle=baseline_pack(&host,buffers,0,seq);
   struct rte_mbuf *out=reuse_pack(&host,buffers,0,seq,m);
   assert(out==m&&out->pool==&rx&&out->refcnt==1&&out->nb_segs==1);
   assert(out->ol_flags==0&&out->packet_type==0&&out->tx_offload==0&&out->next==NULL);
   assert(out->pkt_len==oracle->pkt_len&&out->data_len==oracle->data_len);
   assert(!memcmp(rte_pktmbuf_mtod(out,void *),rte_pktmbuf_mtod(oracle,void *),8256));
   for(unsigned j=0;j<8192;j++)assert(rx_copy[j]==0x6d);
   for(unsigned j=128+8256;j<sizeof(m->storage);j++)assert(m->storage[j]==0x6d);
   free(out);free(oracle);cases++;
   if(i%64==0) {
    control_size=((i/64)%2)?63:512;
    oracle=baseline_pack(&host,buffers,1,0);out=reuse_pack(&host,buffers,1,0,NULL);
    assert(out->pool==&tx&&!memcmp(rte_pktmbuf_mtod(out,void *),rte_pktmbuf_mtod(oracle,void *),8256));
    free(out);free(oracle);cases++;
    oracle=baseline_pack(&host,buffers,0,seq);out=reuse_pack(&host,buffers,0,seq,NULL);
    assert(out->pool==&tx&&!memcmp(rte_pktmbuf_mtod(out,void *),rte_pktmbuf_mtod(oracle,void *),8256));
    free(out);free(oracle);cases++;
   }
  }
 }
 unsigned ownership=ownership_cases(&host,buffers);
 printf("{\"status\":\"C_packet_guard_ownership_pass\",\"packet_cases\":%u,\"ownership_cases\":%u,\"hardware_used\":false}\n",cases,ownership);
 return 0;
}
