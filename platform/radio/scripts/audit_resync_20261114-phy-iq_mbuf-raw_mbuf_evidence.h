/* Independent probe only. Callback never changes, drops, or retains an mbuf.
 * Eight full frames are copied before the unchanged lower consumes them.
 * Allocation/IO/hashing are absent from the callback; producer CPU is unchanged.
 */
#ifndef RAW_MBUF_EVIDENCE_H
#define RAW_MBUF_EVIDENCE_H
#include <rte_mbuf.h>
#include <stdatomic.h>
#include <errno.h>
#define MBE_COUNT 8
#define MBE_MAX_BYTES 9000
#define MBE_HEADER_BYTES 50
#define MBE_PACKET_SAMPLES 960
#define MBE_EXPECTED_BYTES (MBE_HEADER_BYTES+2*MBE_PACKET_SAMPLES*4)
static const uint32_t mbe_offsets[MBE_COUNT]={0,1,31,32,1279,1280,2559,5119};
typedef struct {
  _Atomic unsigned state,duplicates;
  uint64_t q;
  uint32_t pkt_len,data_len,nb_segs,copied;
  uint16_t port,queue;
  unsigned char raw[MBE_MAX_BYTES];
} mbe_record;
static struct {
  _Atomic unsigned armed;
  bool requested;
  uint64_t firstq;
  mbe_record records[MBE_COUNT];
  const struct rte_eth_rxtx_callback *handles[2];
} mbe;
static void mbe_prepare(bool requested)
{
  memset(&mbe,0,sizeof(mbe));mbe.requested=requested;
  if(requested)for(unsigned i=0;i<MBE_COUNT;i++)for(unsigned k=0;k<MBE_MAX_BYTES;k+=4096)
    ((volatile unsigned char*)mbe.records[i].raw)[k]=0;
}
static uint16_t mbe_rx(uint16_t port,uint16_t queue,struct rte_mbuf **packets,
                       uint16_t count,uint16_t max_packets,void *unused)
{
  (void)max_packets;(void)unused;
  if(!atomic_load_explicit(&mbe.armed,memory_order_acquire))return count;
  for(unsigned i=0;i<count;i++){
    struct rte_mbuf *m=packets[i];uint64_t word;
    if(m->pkt_len<MBE_HEADER_BYTES)continue;
    const void *control=rte_pktmbuf_read(m,42,8,&word);
    if(!control)continue;if(control!=&word)memcpy(&word,control,8);
    if((word&UINT64_C(0xffff000000000000))!=UINT64_C(0x1111000000000000))continue;
    uint64_t q=word&UINT64_C(0xffffffffffff);
    if(q<mbe.firstq||q-mbe.firstq>5119)continue;
    unsigned which=MBE_COUNT;
    for(unsigned k=0;k<MBE_COUNT;k++)if(q==mbe.firstq+mbe_offsets[k]){which=k;break;}
    if(which==MBE_COUNT)continue;
    mbe_record *r=&mbe.records[which];unsigned empty=0;
    if(!atomic_compare_exchange_strong_explicit(&r->state,&empty,1,memory_order_acquire,memory_order_relaxed)){
      atomic_fetch_add_explicit(&r->duplicates,1,memory_order_relaxed);continue;
    }
    r->q=q;r->port=port;r->queue=queue;r->pkt_len=m->pkt_len;r->data_len=m->data_len;r->nb_segs=m->nb_segs;
    r->copied=0;
    if(m->pkt_len<=MBE_MAX_BYTES){
      const void *p=rte_pktmbuf_read(m,0,m->pkt_len,r->raw);
      if(p){if(p!=r->raw)memcpy(r->raw,p,m->pkt_len);r->copied=m->pkt_len;}
    }
    atomic_store_explicit(&r->state,2,memory_order_release);
  }
  return count;
}
static int mbe_install(void)
{
  if(!mbe.requested)return 0;
  if(!atomic_is_lock_free(&mbe.armed)||!atomic_is_lock_free(&mbe.records[0].state))return -1;
  /* Queue0 must already be configured: install after dpdk_device_start/barrier.
   * DPDK supports callback registration on an existing queue. We never free a
   * callback handle while the poll loop can access it; process exit owns it.
   */
  for(unsigned p=0;p<2;p++){
    mbe.handles[p]=rte_eth_add_rx_callback(p,0,mbe_rx,NULL);
    if(!mbe.handles[p])return -1;
  }
  return 0;
}
static void mbe_arm(uint64_t firstq)
{if(mbe.requested){mbe.firstq=firstq;atomic_store_explicit(&mbe.armed,1,memory_order_release);}}
static void mbe_disarm(void)
{atomic_store_explicit(&mbe.armed,0,memory_order_release);}
static int mbe_file(const char *leaf,const void *data,size_t bytes)
{
  FILE *f=fopen(leaf,"wbx");if(!f)return -1;
  bool okay=fwrite(data,1,bytes,f)==bytes;if(fclose(f))okay=false;return okay?0:-1;
}
static int mbe_dump(int32_t *data[2],const unsigned char *valid,uint64_t firstq)
{
  if(!mbe.requested)return 0;
  if(firstq!=mbe.firstq)return -1;
  FILE *f=fopen("mbuf-evidence.json","wx");if(!f)return -1;
  fprintf(f,"{\"schema\":1,\"scope\":\"selected_raw_receive_mbufs_before_lower_copy\",\"first_q\":%" PRIu64 ",\"expected_frame_bytes\":%u,\"requested_records\":8,\"records\":[",firstq,MBE_EXPECTED_BYTES);
  bool okay=true;
  for(unsigned i=0;i<MBE_COUNT;i++){
    mbe_record *r=&mbe.records[i];unsigned state=atomic_load_explicit(&r->state,memory_order_acquire);
    fprintf(f,"%s{\"index\":%u,\"expected_q\":%" PRIu64 ",\"capture_state\":%u",i?",":"",i,firstq+mbe_offsets[i],state);
    if(state!=2){fprintf(f,",\"status\":\"missing_or_inflight\"}");continue;}
    unsigned duplicate=atomic_load_explicit(&r->duplicates,memory_order_relaxed);
    bool complete=r->copied==r->pkt_len&&r->pkt_len>=MBE_EXPECTED_BYTES;
    bool lower_contiguous=complete&&r->nb_segs==1&&r->data_len>=MBE_EXPECTED_BYTES;
    unsigned qindex=mbe_offsets[i];bool fresh=valid[qindex]==1;
    char leaf[80];snprintf(leaf,sizeof(leaf),"mbuf-%02u.bin",i);
    if(r->copied&&mbe_file(leaf,r->raw,r->copied))okay=false;
    fprintf(f,",\"q\":%" PRIu64 ",\"physical_port\":%u,\"queue\":%u,\"pkt_len\":%u,\"data_len\":%u,\"nb_segs\":%u,\"copied_bytes\":%u,\"duplicates\":%u,\"full_packet_available\":%s,\"lower_contiguous_payload\":%s,\"same_q_ring_fresh\":%s,\"packet_file\":\"%s\",\"channels\":[",r->q,r->port,r->queue,r->pkt_len,r->data_len,r->nb_segs,r->copied,duplicate,complete?"true":"false",lower_contiguous?"true":"false",fresh?"true":"false",leaf);
    for(unsigned c=0;c<2;c++){
      const int32_t *ring=data[c]+(size_t)qindex*MBE_PACKET_SAMPLES;
      snprintf(leaf,sizeof(leaf),"ring-packet-%02u-ch%u.iq16",i,c);
      if(mbe_file(leaf,ring,MBE_PACKET_SAMPLES*4))okay=false;
      bool equal=complete&&!memcmp(r->raw+MBE_HEADER_BYTES+c*MBE_PACKET_SAMPLES*4,ring,MBE_PACKET_SAMPLES*4);
      fprintf(f,"%s{\"channel\":%u,\"ring_file\":\"%s\",\"payload_matches_ring\":%s,\"comparison_valid\":%s}",c?",":"",c,leaf,complete?(equal?"true":"false"):"null",(complete&&fresh&&!duplicate)?"true":"false");
    }
    fprintf(f,"]}");
  }
  fprintf(f,"],\"does_not_prove_RF_quality\":true}\n");if(ferror(f))okay=false;if(fclose(f))okay=false;return okay?0:-1;
}
static int mbe_selftest(void)
{
  unsigned char bytes[MBE_EXPECTED_BYTES];memset(bytes,0,sizeof(bytes));
  struct rte_mbuf m={0};m.buf_addr=bytes;m.buf_len=sizeof(bytes);m.data_off=0;m.pkt_len=sizeof(bytes);m.data_len=sizeof(bytes);m.nb_segs=1;
  struct rte_mbuf *list[]={&m};uint64_t first=UINT64_C(11594482528);
  mbe_prepare(true);mbe_arm(first);
  for(unsigned i=0;i<MBE_COUNT;i++){
    uint64_t word=UINT64_C(0x1111000000000000)|(first+mbe_offsets[i]);memcpy(bytes+42,&word,8);
    for(unsigned b=MBE_HEADER_BYTES;b<sizeof(bytes);b++)bytes[b]=(unsigned char)(b+17*i);
    if(mbe_rx(0,0,list,1,1,NULL)!=1)return 101;
    if(atomic_load(&mbe.records[i].state)!=2||memcmp(mbe.records[i].raw,bytes,sizeof(bytes)))return 102;
  }
  mbe_rx(0,0,list,1,1,NULL);if(atomic_load(&mbe.records[7].duplicates)!=1)return 103;
  mbe_disarm();mbe_rx(0,0,list,1,1,NULL);if(atomic_load(&mbe.records[7].duplicates)!=1)return 104;
  mbe_prepare(true);mbe_arm(first);uint64_t word=UINT64_C(0x1111000000000000)|first;memcpy(bytes+42,&word,8);
  m.pkt_len=m.data_len=100;mbe_rx(0,0,list,1,1,NULL);
  if(mbe.records[0].copied!=100||mbe.records[0].pkt_len>=MBE_EXPECTED_BYTES)return 105;
  mbe_prepare(true);mbe_arm(first);m.pkt_len=m.data_len=49;mbe_rx(0,0,list,1,1,NULL);
  if(atomic_load(&mbe.records[0].state))return 106;
  mbe_disarm();puts("MBUF_SELFTEST passed eight exact q payloads, duplicate, disarmed, short frame/header; no EAL/RF");return 0;
}
#endif
