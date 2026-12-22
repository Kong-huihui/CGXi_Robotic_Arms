"""Standalone ASan-test source from actual old/patched UE writer+packet blocks."""
from pathlib import Path

w=Path(__file__).resolve().parents[1]
b=w/'audit_vendor_rf'
old_oai=(b/'ue_oaiif.c').read_text(encoding='utf-8')
new_oai=(b/'ue_tx_layout_preview/oai_if.c').read_text(encoding='utf-8')
old_drv=(b/'ue_driver.c').read_text(encoding='utf-8')
new_drv=(b/'ue_tx_layout_preview/dpdkrf_lib.c').read_text(encoding='utf-8')
def writer(s,name):
    first=s.index('int32_t trx_dpdkrf_write(');last=s.index('void trx_dpdkrf_gainRx',first)
    return s[first:last].replace('trx_dpdkrf_write(',name+'(',1)
def packet(s,name):
    first=s.index('uint64_t txSeqN = rxSeqN + 16 ;')
    last=s.index('\n\t\t\t\t\t\tnum_tx++;',first)
    body=s[first:last]
    return '''static struct test_packet *'''+name+'''(uint64_t rxSeqN,struct ST_DEV_CFG *host) {
 int mm=host->nSampPerPack,nn,num_tx=0;int32_t *pBufTx[2];struct test_packet *txp[1];
'''+body+'''
 return txp[0];
}
'''
test=r'''
#define _GNU_SOURCE
#define DPDKRF_UE_TX_LAYOUT_DEFINE
__HEADER__
#include <assert.h>
#include <stdarg.h>
#define F UE_TX_LAYOUT_FRAME
#define P UE_TX_LAYOUT_PACKET
#define SAMPLE_PER_PACKAGE P
static unsigned checks;
static int fake_printf(const char *f,...) {(void)f;return 0;}
#define printf fake_printf
static int32_t rings[2][2][F+P];
static int32_t (*gDpdkBufTx)[F+P]=rings[0];
static uint64_t slot0_timestamp=(uint64_t)F*10000000U;
static int g_frame_samples_num=F,g_slot_samples_num=61440,gloopBackDataDelay=1473;
static int64_t lastFrameIdxTx[2]={0,0},txtime_late;
static int txlate_cnt,txlate_cnt1;
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-variable"
__OLD_WRITER__
__NEW_WRITER__
#pragma GCC diagnostic pop
#undef printf
struct ST_DEV_CFG {int nSampPerPack,nPackPerFrame,samplsPerFrame;int32_t *txBuf[2];};
struct test_packet {uint64_t q;int32_t data[2][P];};
static struct test_packet packed;
static struct test_packet *dpdk_dataPack(struct ST_DEV_CFG *host,int32_t **buf,int ctrl,int q) {
 assert(ctrl==0);assert(host->nSampPerPack==(int)P);
 packed.q=(unsigned)q;
 memcpy(packed.data[0],buf[0],P*4);memcpy(packed.data[1],buf[1],P*4);
 return &packed;
}
__OLD_PACKET__
__NEW_PACKET__

static void setup_host(struct ST_DEV_CFG *host,int index) {
 host->nSampPerPack=P;host->nPackPerFrame=F/P;host->samplsPerFrame=F;
 host->txBuf[0]=rings[index][0];host->txBuf[1]=rings[index][1];
}
int main(int argc,char **argv) {
 static int32_t input[F];
 uint8_t *buffers[]={(uint8_t *)input};
 for(unsigned i=0;i<F;i++) input[i]=(int32_t)(1U+(i*17U)%30000U);
 unsetenv("DPDKRF_IQ_DIAGNOSTICS");
 if(argc>1) {
  setenv("DPDKRF_UE_ALIGNED_TX_LAYOUT","1",1);
  if(!strcmp(argv[1],"badconfig")) dpdkrf_ue_tx_layout_configure(1,2,1,0,F,P);
  else {
   dpdkrf_ue_tx_layout_configure(1,1,1,0,F,P);
   if(!strcmp(argv[1],"baddelay")) dpdkrf_ue_tx_layout_writer_offset(0,1,1,1460);
   else if(!strcmp(argv[1],"badcc")) dpdkrf_ue_tx_layout_writer_offset(0,1,2,1473);
   else if(!strcmp(argv[1],"badcount")) dpdkrf_ue_tx_layout_writer_offset(0,F+1,1,1473);
   else if(!strcmp(argv[1],"badpacket")) dpdkrf_ue_tx_layout_packet_offset(0,2048,600,F);
   else abort();
  }
  return 99;
 }
 unsetenv("DPDKRF_UE_ALIGNED_TX_LAYOUT");
 dpdkrf_ue_tx_layout_configure(99,99,99,99,1,1);
 assert(!dpdkrf_ue_aligned_tx_enabled);
 assert(dpdkrf_ue_tx_layout_writer_offset(-1,-1,99,-1)==-1);checks++;
 const int64_t deltas[]={-(int64_t)F-1,-(int64_t)F,-(int64_t)F+1,-1,0,1,1472,1473,1474,
                          F-1,F,F+1,2*F-1,2*F,2*F+1};
 const int counts[]={1,959,960,961,61440,F};
 for(int mode=0;mode<2;mode++) {
  if(mode)setenv("DPDKRF_UE_ALIGNED_TX_LAYOUT","1",1);else unsetenv("DPDKRF_UE_ALIGNED_TX_LAYOUT");
  dpdkrf_ue_tx_layout_configure(1,1,1,0,F,P);
  for(unsigned d=0;d<sizeof(deltas)/sizeof(deltas[0]);d++)
  for(unsigned n=0;n<sizeof(counts)/sizeof(counts[0]);n++) {
   memset(rings,0xa5,sizeof(rings));
   uint64_t t=slot0_timestamp+deltas[d];
   gDpdkBufTx=rings[0];int a=original_writer(buffers,counts[n],t,1);
   gDpdkBufTx=rings[1];int c=patched_writer(buffers,counts[n],t,1);
   assert(a==c);
   if(deltas[d]<0 || deltas[d]>(int64_t)(2*F)) assert(c==0);
   else assert(c==counts[n]);
   for(unsigned i=0;i<F;i++) {
    unsigned source=mode?(i+1473U)%F:i;
    assert(rings[1][0][i]==rings[0][0][source]);
   }
   assert(!memcmp(rings[0][1],rings[1][1],sizeof(rings[0][1])));
   for(unsigned i=F;i<F+P;i++) assert(rings[0][0][i]==rings[1][0][i]);
   checks++;
  }
 }
 /* Full periodic-frame content lets first-cycle payloads compare exactly at
  * every boundary, including shifted-reader crossing. This is not a live
  * generation proof. Second cycle deliberately omits all OAI writes. */
 memset(rings,0,sizeof(rings));
 dpdkrf_ue_aligned_tx_enabled=1;
 gDpdkBufTx=rings[0];assert(original_writer(buffers,F,slot0_timestamp,1)==(int)F);
 gDpdkBufTx=rings[1];assert(patched_writer(buffers,F,slot0_timestamp,1)==(int)F);
 struct ST_DEV_CFG hosts[2];setup_host(&hosts[0],0);setup_host(&hosts[1],1);
 uint64_t q0=slot0_timestamp/P;
 for(unsigned q=0;q<F/P;q++) {
  struct test_packet a=*original_packet(q0+q-16,&hosts[0]);
  struct test_packet c=*patched_packet(q0+q-16,&hosts[1]);
  assert(a.q==c.q);assert(!memcmp(a.data,c.data,sizeof(a.data)));checks++;
 }
 unsigned old_left=0,new_left=0;
 for(unsigned i=0;i<F;i++){old_left+=rings[0][0][i]!=0;new_left+=rings[1][0][i]!=0;}
 assert(old_left==513 && new_left==0);checks++;
 unsigned different_words=0,old_replayed=0,new_replayed=0;
 for(unsigned q=0;q<F/P;q++) {
  struct test_packet a=*original_packet(q0+F/P+q-16,&hosts[0]);
  struct test_packet c=*patched_packet(q0+F/P+q-16,&hosts[1]);
  assert(a.q==c.q);
  for(unsigned i=0;i<P;i++) {
   different_words+=a.data[0][i]!=c.data[0][i];
   old_replayed+=a.data[0][i]!=0;new_replayed+=c.data[0][i]!=0;
  }
  assert(!memcmp(a.data[1],c.data[1],P*4));checks++;
 }
 assert(different_words==513 && old_replayed==513 && new_replayed==0);checks++;
 printf("PASS paired UE TX layout: %u cases, default off, fixed1473, frame/negative/overdue write admission preserved, first-cycle IQ identical, omitted-write cycle replay old=%u new=%u\n",checks,old_replayed,new_replayed);
 return 0;
}
'''.replace('__HEADER__',(w/'vendor_rf_ue_tx_layout.h').read_text(encoding='utf-8')).replace('__OLD_WRITER__',writer(old_oai,'original_writer')).replace('__NEW_WRITER__',writer(new_oai,'patched_writer')).replace('__OLD_PACKET__',packet(old_drv,'original_packet')).replace('__NEW_PACKET__',packet(new_drv,'patched_packet'))
out=b/'ue_tx_layout_test.c';out.write_text(test,encoding='utf-8');print(out)
