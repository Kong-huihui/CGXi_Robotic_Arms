
#define _GNU_SOURCE
#define DPDKRF_UE_TX_LAYOUT_DEFINE
/* UE-only paired TX layout experiment, fixed delay1473, default off.
 * Existing writer-admission checks remain before the coordinate transform.
 * Off: writer(T), packet(t+D). On: writer(T-D), packet(t).
 * Both carry OAI generation t+D; only the physical ring/clear layout changes.
 */
#ifndef VENDOR_RF_UE_TX_LAYOUT_H
#define VENDOR_RF_UE_TX_LAYOUT_H
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define UE_TX_LAYOUT_FRAME 1228800U
#define UE_TX_LAYOUT_PACKET 960U
#define UE_TX_LAYOUT_PACKETS (UE_TX_LAYOUT_FRAME/UE_TX_LAYOUT_PACKET)
#define UE_TX_LAYOUT_DELAY 1473

#ifdef DPDKRF_UE_TX_LAYOUT_DEFINE
int dpdkrf_ue_aligned_tx_enabled;
#else
extern int dpdkrf_ue_aligned_tx_enabled;
#endif

static inline void dpdkrf_ue_tx_layout_fail(const char *message)
{
    fprintf(stderr,"DPDKRF_UE_ALIGNED_TX_LAYOUT incompatible: %s\n",message);
    abort();
}

/* Before worker creation. The supplier assigns actual delay after creation;
 * the first actual OAI write checks it, rather than trusting startup print0.
 */
static inline void dpdkrf_ue_tx_layout_configure(int tx,int rx,int rate,int attl,
                                               unsigned frame,unsigned packet)
{
    const char *v=getenv("DPDKRF_UE_ALIGNED_TX_LAYOUT");
    dpdkrf_ue_aligned_tx_enabled=v && !strcmp(v,"1");
    if(!dpdkrf_ue_aligned_tx_enabled) return;
    if(tx!=1 || rx!=1 || rate!=1 || attl!=0 || frame!=UE_TX_LAYOUT_FRAME ||
       packet!=UE_TX_LAYOUT_PACKET)
        dpdkrf_ue_tx_layout_fail("requires SISO1, rate1, attl0, frame1228800, packet960");
    printf("DPDKRF_UE_ALIGNED_TX_LAYOUT enabled=1 expected_delay_samples=1473 "
           "writer_minus_delay=1 packet_plus_delay=0 original_write_admission=1\n");
}

/* This is deliberately AFTER original timestamp/bounds acceptance. Accepting
 * negative/one-frame-overdue timestamps would be a separate experiment.
 * Original offset==F aliases ring0; normalize it before shifting coordinates.
 */
static inline int dpdkrf_ue_tx_layout_writer_offset(int accepted_offset,int count,
                                                  int cc,int delay)
{
    if(!dpdkrf_ue_aligned_tx_enabled) return accepted_offset;
    if(accepted_offset<0 || (unsigned)accepted_offset>UE_TX_LAYOUT_FRAME ||
       count<=0 || (unsigned)count>UE_TX_LAYOUT_FRAME || cc!=1 || delay!=UE_TX_LAYOUT_DELAY)
        dpdkrf_ue_tx_layout_fail("actual write violates accepted layout/delay1473");
    return (int)(((unsigned)accepted_offset+UE_TX_LAYOUT_FRAME-(unsigned)delay)%UE_TX_LAYOUT_FRAME);
}

/* Aligned read never crosses F: F is an exact multiple of960. Payload pack and
 * the existing post-pack memset remain unchanged. No TX generation hook exists
 * yet; future hooks must tag actual writer offset and expect OAI time t+1473.
 */
static inline int dpdkrf_ue_tx_layout_packet_offset(uint64_t q,int packet,int packets,int frame)
{
    if(packet!=(int)UE_TX_LAYOUT_PACKET || packets!=(int)UE_TX_LAYOUT_PACKETS ||
       frame!=(int)UE_TX_LAYOUT_FRAME)
        dpdkrf_ue_tx_layout_fail("packet layout changed");
    return (int)((q%UE_TX_LAYOUT_PACKETS)*UE_TX_LAYOUT_PACKET);
}
#endif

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

    txaddr_offset = timestamp - slot0_timestamp;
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
        printf("error: timestamp (%lu) < slot0_timestamp (%lu)", timestamp, slot0_timestamp);
    }

    txaddr_offset = timestamp - slot0_timestamp;
    if (txaddr_offset >= g_frame_samples_num)
       txaddr_offset -= g_frame_samples_num;

    if ((txaddr_offset > g_frame_samples_num) || (txaddr_offset < 0))
    {
        printf("error: txaddr_offset %d, slot0_timestamp (%lu), timestamp (%lu)\n", txaddr_offset, slot0_timestamp, timestamp);
        return 0;
    }

    txaddr_offset=dpdkrf_ue_tx_layout_writer_offset(txaddr_offset,nsamps,cc,gloopBackDataDelay);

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
struct ST_DEV_CFG {int nSampPerPack,nPackPerFrame,samplsPerFrame;int32_t *txBuf[2];};
struct test_packet {uint64_t q;int32_t data[2][P];};
static struct test_packet packed;
static struct test_packet *dpdk_dataPack(struct ST_DEV_CFG *host,int32_t **buf,int ctrl,int q) {
 assert(ctrl==0);assert(host->nSampPerPack==(int)P);
 packed.q=(unsigned)q;
 memcpy(packed.data[0],buf[0],P*4);memcpy(packed.data[1],buf[1],P*4);
 return &packed;
}
static struct test_packet *original_packet(uint64_t rxSeqN,struct ST_DEV_CFG *host) {
 int mm=host->nSampPerPack,nn,num_tx=0;int32_t *pBufTx[2];struct test_packet *txp[1];
uint64_t txSeqN = rxSeqN + 16 ;
                        nn = ((txSeqN) % (host->nPackPerFrame)) * mm + gloopBackDataDelay;
                        if (nn > host->samplsPerFrame)
                          nn -= host->samplsPerFrame;
                        else if (nn +mm > host->samplsPerFrame)
                        {
                            memcpy((host->txBuf[0]) + host->samplsPerFrame, (host->txBuf[0]), (nn +mm -host->samplsPerFrame)* 4);
                            memcpy((host->txBuf[1]) + host->samplsPerFrame, (host->txBuf[1]), (nn +mm -host->samplsPerFrame)* 4);
                        }
                        pBufTx[0] = (host->txBuf[0]) + nn;
                        pBufTx[1] = (host->txBuf[1]) + nn;

                        txp[num_tx] = dpdk_dataPack(host, pBufTx, 0, txSeqN);
#ifndef RF_MODE0
                        memset(pBufTx[0], 0, mm * sizeof(int32_t));
                        memset(pBufTx[1], 0, mm * sizeof(int32_t));
#endif
 return txp[0];
}

static struct test_packet *patched_packet(uint64_t rxSeqN,struct ST_DEV_CFG *host) {
 int mm=host->nSampPerPack,nn,num_tx=0;int32_t *pBufTx[2];struct test_packet *txp[1];
uint64_t txSeqN = rxSeqN + 16 ;
                        if (dpdkrf_ue_aligned_tx_enabled) {
                            nn=dpdkrf_ue_tx_layout_packet_offset(txSeqN,mm,host->nPackPerFrame,host->samplsPerFrame);
                        } else {
                        nn = ((txSeqN) % (host->nPackPerFrame)) * mm + gloopBackDataDelay;
                        if (nn > host->samplsPerFrame)
                          nn -= host->samplsPerFrame;
                        else if (nn +mm > host->samplsPerFrame)
                        {
                            memcpy((host->txBuf[0]) + host->samplsPerFrame, (host->txBuf[0]), (nn +mm -host->samplsPerFrame)* 4);
                            memcpy((host->txBuf[1]) + host->samplsPerFrame, (host->txBuf[1]), (nn +mm -host->samplsPerFrame)* 4);
                        }
                        }
                        pBufTx[0] = (host->txBuf[0]) + nn;
                        pBufTx[1] = (host->txBuf[1]) + nn;

                        txp[num_tx] = dpdk_dataPack(host, pBufTx, 0, txSeqN);
#ifndef RF_MODE0
                        memset(pBufTx[0], 0, mm * sizeof(int32_t));
                        memset(pBufTx[1], 0, mm * sizeof(int32_t));
#endif
 return txp[0];
}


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
