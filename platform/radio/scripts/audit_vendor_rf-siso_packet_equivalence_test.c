
#define _GNU_SOURCE
#define DPDKRF_GNB_SISO_COPY_DEFINE
/* Experimental gNB-only software-copy reductions. Wire packet count, sequence,
 * headers, channel0 IQ, and control payloads are unchanged. Independent bits
 * permit rx-skip, tx-zero, or both. Do not use for calibration/multichannel IQ.
 */
#ifndef VENDOR_RF_SISO_COPY_H
#define VENDOR_RF_SISO_COPY_H
#include <stdatomic.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

enum { DPDKRF_GNB_COPY_OFF=0, DPDKRF_GNB_COPY_RX_SKIP=1, DPDKRF_GNB_COPY_TX_ZERO=2,
       DPDKRF_GNB_COPY_BOTH=DPDKRF_GNB_COPY_RX_SKIP|DPDKRF_GNB_COPY_TX_ZERO };
#ifdef DPDKRF_GNB_SISO_COPY_DEFINE
_Atomic unsigned dpdkrf_gnb_copy_mode;
#else
extern _Atomic unsigned dpdkrf_gnb_copy_mode;
#endif

static inline unsigned dpdkrf_gnb_copy_mode_get(void) {
  return atomic_load_explicit(&dpdkrf_gnb_copy_mode,memory_order_relaxed);
}

/* Called after TX/RX rings have been zeroed, before launching packet worker. */
static inline void dpdkrf_gnb_siso_copy_configure(int tx,int rx,int rate,int attl) {
  const char *v=getenv("DPDKRF_GNB_SISO_COPY_MODE");
  unsigned mode=DPDKRF_GNB_COPY_OFF;
  if(v && *v && strcmp(v,"off")) {
    if(!strcmp(v,"rx-skip")) mode=DPDKRF_GNB_COPY_RX_SKIP;
    else if(!strcmp(v,"tx-zero")) mode=DPDKRF_GNB_COPY_TX_ZERO;
    else if(!strcmp(v,"both")) mode=DPDKRF_GNB_COPY_BOTH;
    else { fprintf(stderr,"Invalid DPDKRF_GNB_SISO_COPY_MODE; use off, rx-skip, tx-zero, or both\n"); abort(); }
  }
  if(mode && (tx!=1 || rx!=1 || rate!=1 || attl!=0)) {
    fprintf(stderr,"DPDKRF_GNB_SISO_COPY requires tx=rx=1, dataRate=1, attl=0; got %d,%d,%d,%d\n",tx,rx,rate,attl);
    abort();
  }
  atomic_store_explicit(&dpdkrf_gnb_copy_mode,mode,memory_order_release);
  if(mode) printf("DPDKRF_GNB_SISO_COPY mode=%s tx=1 rx=1 wire_channels=8 packet_count_unchanged=1\n",v);
}

/* Configuration declaration alone is insufficient: fail if OAI later requests
 * another channel. This preserves the proof that channel1..7 TX remain zero
 * and that skipped RX rings are never read by the active OAI path. */
static inline void dpdkrf_gnb_siso_copy_require_cc(int cc,const char *direction) {
  if(dpdkrf_gnb_copy_mode_get() && cc!=1) {
    fprintf(stderr,"DPDKRF_GNB_SISO_COPY rejected %s cc=%d; stop and disable mode for multichannel use\n",direction,cc);
    abort();
  }
}
#endif

#include <stdint.h>
#include <assert.h>
#define SAMPLE_PER_PACKAGE 2048
#define PHY_PACKEGE_HEADER_LEN 64
#define FRAME_TYPE_DATA 0x11111111
#define FRAME_TYPE_CTRL 0x22222222
#define rte_memcpy memcpy
#define rte_exit(...) abort()
struct rte_mbuf { uint32_t pkt_len; uint16_t data_len; _Alignas(64) unsigned char bytes[8256]; };
struct ST_DEV_CFG { void *tx_mp; int32_t *rxBuf[8]; };
static struct rte_mbuf storage;
static struct rte_mbuf *rte_pktmbuf_alloc(void *unused) {
  (void)unused;
  memset(&storage,0xa5,sizeof(storage)); /* Never zero-initialized. */
  return &storage;
}
#define rte_pktmbuf_mtod(m,t) ((t)((m)->bytes))
unsigned dpdk_control_message_size(void) { return 1136; }
void dpdk_debug_tx_control(const void *p) { (void)p; }
static uint64_t packageHead[8] = {0x1100ffeeddccbbaa,
								  0x2000450008554422,
								  0x971140004000001c,
								  0xc06601a8c00a0110,
								  0x108202e16d204,
								  0,
								  0x00000102,
								  0xaaaaaaaa11111111};
static struct rte_mbuf *dpdk_dataPack(struct ST_DEV_CFG *host, int32_t **buf, int ctrlFlag, uint64_t seqN)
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


static void actual_rx_copy(struct ST_DEV_CFG *host,int ant,int nn,void *pData) {
  if (!(dpdkrf_gnb_copy_mode_get() & DPDKRF_GNB_COPY_RX_SKIP) || ant==0)
						rte_memcpy((host->rxBuf[ant]) + nn, pData, SAMPLE_PER_PACKAGE * 4);
}
int main(int argc,char **argv) {
  unsigned char expected[8256],active[8192],zero[8192],control[1136],rxinput[8192];
  static int32_t rxring[8][2048];
  struct ST_DEV_CFG host={0};
  for(int i=0;i<8192;i++) active[i]=rxinput[i]=(unsigned char)(i*17+3);
  for(int i=0;i<1136;i++) control[i]=(unsigned char)(i*29+5);
  memset(zero,0,sizeof(zero));
  for(int i=0;i<8;i++) host.rxBuf[i]=rxring[i];
  if(argc>1) {
    setenv("DPDKRF_GNB_SISO_COPY_MODE","tx-zero",1);
    if(!strcmp(argv[1],"badcc")) {
      dpdkrf_gnb_siso_copy_configure(1,1,1,0);
      dpdkrf_gnb_siso_copy_require_cc(2,"TX");
    } else if(!strcmp(argv[1],"badchannels")) dpdkrf_gnb_siso_copy_configure(2,1,1,0);
    else if(!strcmp(argv[1],"badcal")) dpdkrf_gnb_siso_copy_configure(1,1,1,1);
    else if(!strcmp(argv[1],"badrate")) dpdkrf_gnb_siso_copy_configure(1,1,2,0);
    else abort();
    return 99; /* Every invalid request must abort before reaching here. */
  }
  unsetenv("DPDKRF_PACKET_DIAGNOSTICS");
  const char *modes[]={"off","rx-skip","tx-zero","both"};
  const uint64_t bases[]={0,1ULL<<31,1ULL<<40};
  unsigned checks=0;
  for(unsigned m=0;m<4;m++) {
    setenv("DPDKRF_GNB_SISO_COPY_MODE",modes[m],1);
    dpdkrf_gnb_siso_copy_configure(1,1,1,0);
    dpdkrf_gnb_siso_copy_require_cc(1,"RX");
    dpdkrf_gnb_siso_copy_require_cc(1,"TX");
    unsigned mode=dpdkrf_gnb_copy_mode_get();
    for(unsigned b=0;b<3;b++) for(unsigned ant=0;ant<8;ant++) {
      int32_t *buffers[]={ (int32_t *)(ant?zero:active) };
      uint64_t seq=bases[b]+ant;
      atomic_store(&dpdkrf_gnb_copy_mode,DPDKRF_GNB_COPY_OFF);
      struct rte_mbuf *before=dpdk_dataPack(&host,buffers,0,seq);
      assert(before->pkt_len==8256 && before->data_len==8256);
      memcpy(expected,before->bytes,sizeof(expected));
      atomic_store(&dpdkrf_gnb_copy_mode,mode);
      struct rte_mbuf *after=dpdk_dataPack(&host,buffers,0,seq);
      assert(after->pkt_len==8256 && after->data_len==8256);
      assert(!memcmp(expected,after->bytes,sizeof(expected)));checks++;
    }
    int32_t *ctrl[]={ (int32_t *)control };
    atomic_store(&dpdkrf_gnb_copy_mode,DPDKRF_GNB_COPY_OFF);
    memcpy(expected,dpdk_dataPack(&host,ctrl,1,0)->bytes,sizeof(expected));
    atomic_store(&dpdkrf_gnb_copy_mode,mode);
    assert(!memcmp(expected,dpdk_dataPack(&host,ctrl,1,0)->bytes,sizeof(expected)));checks++;
    assert(!memcmp(storage.bytes+64,control,sizeof(control)));
    for(unsigned k=64+sizeof(control);k<8256;k++) assert(storage.bytes[k]==0);
    memset(rxring,0,sizeof(rxring));
    for(int ant=0;ant<8;ant++) {
      actual_rx_copy(&host,ant,0,rxinput);
      assert(!memcmp(rxring[ant],((mode & DPDKRF_GNB_COPY_RX_SKIP) && ant)?zero:rxinput,8192));checks++;
    }
  }
  setenv("DPDKRF_GNB_SISO_COPY_MODE","off",1);
  dpdkrf_gnb_siso_copy_configure(2,2,2,1); /* Off preserves original multichannel use. */
  dpdkrf_gnb_siso_copy_require_cc(2,"RX");
  printf("PASS: %u actual packet/RX equivalence cases, dirty mbufs,64-bit seq,control padding\n",checks);
}
