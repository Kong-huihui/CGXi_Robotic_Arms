"""Generate an offline test from the ACTUAL patched packet function.

No hardware API is called. Allocator stubs intentionally dirty every mbuf.
Compile generated C with ASan/UBSan; argv 'badcc' checks fail-closed guarding.
"""
from pathlib import Path
import re

workspace=Path(__file__).resolve().parents[1]
source=(workspace/'audit_vendor_rf/generation_preview/siso_copy_preview/dpdkrf_lib.c').read_text(encoding='utf-8')
packet=source[source.index('static uint64_t packageHead'):source.index('#define BURST_SIZE')]
rx=re.search(r'if \(!\(dpdkrf_gnb_copy_mode_get\(\) & DPDKRF_GNB_COPY_RX_SKIP\) \|\| ant==0\)\n\s*rte_memcpy\(\(host->rxBuf\[ant\]\) \+ nn, pData, SAMPLE_PER_PACKAGE \* 4\);',source)[0]
header=(workspace/'vendor_rf_siso_copy.h').read_text(encoding='utf-8')
test=r'''
#define _GNU_SOURCE
#define DPDKRF_GNB_SISO_COPY_DEFINE
__HEADER_CONTENT__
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
__PACKET_FUNCTION__
static void actual_rx_copy(struct ST_DEV_CFG *host,int ant,int nn,void *pData) {
  __RX_COPY_STATEMENT__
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
'''.replace('__HEADER_CONTENT__',header).replace('__PACKET_FUNCTION__',packet).replace('__RX_COPY_STATEMENT__',rx)
out=workspace/'audit_vendor_rf/siso_packet_equivalence_test.c'
out.write_text(test,encoding='utf-8')
print(out)
