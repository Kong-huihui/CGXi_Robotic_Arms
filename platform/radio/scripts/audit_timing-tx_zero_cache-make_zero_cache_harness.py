"""Extract the actual before/after pack bodies into a hardware-free C test."""
from pathlib import Path
ROOT=Path(__file__).resolve().parent
old=(ROOT.parent/'mbuf_reuse/prototype-dpdkrf_lib.c').read_text(encoding='utf-8')
new=(ROOT/'prototype-dpdkrf_lib.c').read_text(encoding='utf-8')
start=old.index('static struct rte_mbuf *dpdk_dataPack(')
globals_c=old[old.index('struct ST_DEV_CFG'):start]
def pack(s,name):return s[s.index('static struct rte_mbuf *dpdk_dataPack('):s.index('\n#define BURST_SIZE')].replace('dpdk_dataPack(',name+'(',1)
prefix=r'''
#define _POSIX_C_SOURCE 200809L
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
struct rte_mbuf;
struct rte_mempool { unsigned size; uint16_t priv_size; struct rte_mbuf *objects; };
struct rte_mbuf {
 struct rte_mempool *pool; struct rte_mbuf *next;
 uint16_t nb_segs,refcnt,data_off,data_len,buf_len,port,vlan_tci,vlan_tci_outer,priv_size;
 uint32_t pkt_len,packet_type; uint64_t ol_flags,tx_offload;
 _Alignas(64) unsigned char private_area[64];
 unsigned char storage[9874]; int owner;
};
static unsigned copy_mode=3,control_size=512,reuse_requested;
static unsigned inject_guard,side;
static uint64_t payload_zero_calls[2];
static struct rte_mbuf *next_allocation;
static unsigned dpdkrf_gnb_copy_mode_get(void) { return copy_mode; }
static int dpdkrf_rx_reuse_requested(void) { return reuse_requested; }
static unsigned rte_mbuf_refcnt_read(const struct rte_mbuf *m) { return m->refcnt; }
static void *rte_mbuf_to_priv(struct rte_mbuf *m) { return m->private_area; }
static uint16_t rte_pktmbuf_priv_size(struct rte_mempool *p) { return p->priv_size; }
static unsigned rte_mempool_obj_iter(struct rte_mempool *p,void (*f)(struct rte_mempool *,void *,void *,unsigned),void *arg) {
 for(unsigned i=0;i<p->size;i++) f(p,arg,&p->objects[i],i);
 return p->size;
}
static void rte_pktmbuf_reset(struct rte_mbuf *m) {
 m->next=NULL;m->pkt_len=0;m->tx_offload=0;m->vlan_tci=0;m->vlan_tci_outer=0;
 m->nb_segs=1;m->port=UINT16_MAX;m->ol_flags&=EXT_ATTACHED_MBUF;
 m->packet_type=0;m->data_off=RTE_PKTMBUF_HEADROOM;m->data_len=0;
}
static struct rte_mbuf *rte_pktmbuf_alloc(struct rte_mempool *pool) {
 struct rte_mbuf *m=next_allocation;assert(m&&m->pool==pool&&m->owner==0);
 m->owner=1;m->refcnt=1;m->ol_flags=0;rte_pktmbuf_reset(m);
 if(inject_guard==1)m->data_off=64;
 if(inject_guard==2)m->nb_segs=2;
 if(inject_guard==3)m->refcnt=2;
 if(inject_guard==4)m->ol_flags=IND_ATTACHED_MBUF;
 if(inject_guard==5)m->ol_flags=EXT_ATTACHED_MBUF;
 if(inject_guard==6)m->buf_len=8000;
 if(inject_guard==7)m->priv_size=0;
 return m;
}
static void *tracked_memset(void *p,int v,size_t n) {
 if(n==8192&&v==0)payload_zero_calls[side]++;
 return memset(p,v,n);
}
#define memset tracked_memset
unsigned dpdk_control_message_size(void) { return control_size; }
void dpdk_debug_tx_control(const void *p) { (void)p; }
#include "vendor_rf_tx_zero_cache.h"
'''
main=r'''
#undef memset
#define NP 257
static struct rte_mbuf aa[NP],bb[NP];
static uint64_t seed=UINT64_C(0x123acb7123449875),cases,total_returned,total_accepted,total_short;
static unsigned rnd(void) { seed^=seed<<13;seed^=seed>>7;seed^=seed<<17;return (unsigned)seed; }
static void init_pool(struct rte_mempool *p,struct rte_mbuf *m,unsigned priv) {
 p->size=NP;p->priv_size=priv;p->objects=m;
 for(unsigned i=0;i<NP;i++) {
  memset(&m[i],0,sizeof(m[i]));m[i].pool=p;m[i].priv_size=priv;m[i].buf_len=sizeof(m[i].storage);
  m[i].refcnt=1;memset(m[i].storage,0x71+(i%31),sizeof(m[i].storage));
  memset(m[i].private_area,0xee,64);
 }
}
static void reset_case(struct rte_mempool *a,struct rte_mempool *b,int enabled) {
 init_pool(a,aa,0);init_pool(b,bb,enabled?64:0);
 dpdkrf_zero_enabled=enabled;dpdkrf_zero_faulted=0;dpdkrf_zero_first=1;dpdkrf_zero_first_hit=0;dpdkrf_zero_pool=NULL;
 if(enabled) {
  dpdkrf_zero_initialize_pool(b);
  for(unsigned i=0;i<NP;i++)assert(((struct dpdkrf_zero_state *)bb[i].private_area)->state==DPDKRF_ZERO_DIRTY);
 }
 inject_guard=0;
}
static void pair_pack(struct ST_DEV_CFG *a,struct ST_DEV_CFG *b,unsigned index,int32_t **iq,int ctrl,uint64_t sn) {
 side=0;next_allocation=&aa[index];struct rte_mbuf *x=baseline_pack(a,iq,ctrl,sn,NULL);
 side=1;next_allocation=&bb[index];struct rte_mbuf *y=cache_pack(b,iq,ctrl,sn,NULL);
 assert(x->pkt_len==8256&&y->pkt_len==8256&&x->data_len==y->data_len);
 assert(!memcmp(rte_pktmbuf_mtod(x,unsigned char *),rte_pktmbuf_mtod(y,unsigned char *),8256));
 assert(x->pool==a->tx_mp&&y->pool==b->tx_mp);
 cases++;
}
static void pair_free(unsigned i,int expected) {
 assert(aa[i].owner==expected&&bb[i].owner==expected);
 aa[i].owner=bb[i].owner=0;total_returned++;
}
static void random_lifecycle(int enabled,unsigned bursts) {
 struct rte_mempool a,b;reset_case(&a,&b,enabled);
 struct ST_DEV_CFG ha={.tx_mp=&a},hb={.tx_mp=&b};
 int32_t iqbuf[2048];int32_t *iq[]={iqbuf};unsigned pending[NP],pending_n=0;
 uint64_t z0=payload_zero_calls[1],dirty_writes=0;
 for(unsigned turn=0;turn<bursts;turn++) {
  unsigned release= pending_n>128 ? pending_n : (pending_n ? rnd()%(pending_n+1):0);
  for(unsigned j=0;j<release;j++)pair_free(pending[j],2);
  memmove(pending,pending+release,(pending_n-release)*sizeof(*pending));pending_n-=release;
  unsigned n=1+rnd()%65,items[65];
  for(unsigned j=0;j<n;j++) {
   unsigned k=rnd()%NP;while(aa[k].owner)k=(k+1)%NP;items[j]=k;
   for(unsigned q=0;q<2048;q++)iqbuf[q]=(int32_t)(rnd()^q);
   int ctrl=(rnd()%17)==0;unsigned sizes[]={0,1,2,511,512,8191,8192};
   control_size=sizes[rnd()%7];uint64_t sn=((uint64_t)rnd()<<32)|rnd();
   pair_pack(&ha,&hb,k,iq,ctrl,sn);
   if(ctrl||(sn&7)==0)dirty_writes++;
  }
  unsigned accepted=rnd()%(n+1);
  for(unsigned j=0;j<accepted;j++) { aa[items[j]].owner=bb[items[j]].owner=2;pending[pending_n++]=items[j];total_accepted++; }
  for(unsigned j=accepted;j<n;j++) { pair_free(items[j],1);total_short++; }
  assert(pending_n<=NP);
 }
 for(unsigned j=0;j<pending_n;j++)pair_free(pending[j],2);
 for(unsigned k=0;k<NP;k++)assert(aa[k].owner==0&&bb[k].owner==0);
 /* Control itself fully zeros, so total includes one CTRL memset plus the
  * next unused-bank clear. Every other post-start clear needs a dirty writer. */
 if(enabled)assert(payload_zero_calls[1]-z0<=NP+2*dirty_writes);
}
static void exact_transitions(void) {
 struct rte_mempool a,b;reset_case(&a,&b,1);struct ST_DEV_CFG ha={.tx_mp=&a},hb={.tx_mp=&b};
 int32_t samples[2048];for(unsigned i=0;i<2048;i++)samples[i]=0x12340000+i;
 int32_t *iq[]={samples};uint64_t before=payload_zero_calls[1];
 const unsigned banks[]={1,2,7,0,3,4,5,0,7,6};
 for(unsigned j=0;j<10;j++) {pair_pack(&ha,&hb,0,iq,0,banks[j]);pair_free(0,1);}
 assert(payload_zero_calls[1]-before==3); /* first + two active-bank invalidations */
 for(unsigned size=0;size<=8192;size+=256) {
  control_size=size;pair_pack(&ha,&hb,0,iq,1,0);pair_free(0,1);
  uint64_t z=payload_zero_calls[1];pair_pack(&ha,&hb,0,iq,0,7);pair_free(0,1);
  assert(payload_zero_calls[1]==z+1); /* even zero-length CTRL invalidates conservatively */
 }
}
static void fallback_cases(void) {
 for(unsigned g=1;g<=8;g++) {
  struct rte_mempool a,b;reset_case(&a,&b,1);struct ST_DEV_CFG ha={.tx_mp=&a},hb={.tx_mp=&b};
  int32_t samples[2048];memset(samples,0x51,sizeof(samples));int32_t *iq[]={samples};
  pair_pack(&ha,&hb,0,iq,0,7);pair_free(0,1); /* seed CLEAN */
  inject_guard=g;
  if(g==8)((struct dpdkrf_zero_state*)bb[0].private_area)->state=0xdeadbeef;
  pair_pack(&ha,&hb,0,iq,0,0);pair_free(0,1); /* unexpected active writer */
  assert(dpdkrf_zero_faulted);inject_guard=0;
  bb[0].priv_size=64;aa[0].buf_len=bb[0].buf_len=9874;
  for(unsigned j=0;j<16;j++) {
   uint64_t z=payload_zero_calls[1];pair_pack(&ha,&hb,0,iq,0,1+(j%7));pair_free(0,1);
   assert(payload_zero_calls[1]==z+1); /* sticky fallback is full original zero */
  }
 }
}
static void corrupted_first_hit(void) {
 struct rte_mempool a,b;reset_case(&a,&b,1);struct ST_DEV_CFG ha={.tx_mp=&a},hb={.tx_mp=&b};
 int32_t samples[2048]={0};int32_t *iq[]={samples};
 pair_pack(&ha,&hb,0,iq,0,1);pair_free(0,1);
 assert(!dpdkrf_zero_first_hit);
 bb[0].storage[128+64+8191]=0xa7; /* Bad claimed-CLEAN byte, before first skip. */
 uint64_t z=payload_zero_calls[1];pair_pack(&ha,&hb,0,iq,0,7);pair_free(0,1);
 assert(dpdkrf_zero_faulted&&!dpdkrf_zero_first_hit&&payload_zero_calls[1]==z+1);
 for(unsigned j=0;j<9;j++) {
  z=payload_zero_calls[1];pair_pack(&ha,&hb,0,iq,0,1+j%7);pair_free(0,1);
  assert(payload_zero_calls[1]==z+1);
 }
}
int main(int argc,char **argv) {
 if(argc==2) {
  if(!strcmp(argv[1],"--config-reuse"))reuse_requested=1;
  if(!strcmp(argv[1],"--config-nosiso"))copy_mode=1;
  return dpdkrf_zero_configure()==1?0:2;
 }
 random_lifecycle(0,2000);random_lifecycle(1,10000);exact_transitions();fallback_cases();corrupted_first_hit();
 printf("{\"status\":\"pass\",\"packet_byte_cases\":%llu,\"tx_accepted\":%llu,\"tx_short_freed\":%llu,\"returned_once\":%llu,\"baseline_8192_zero_calls\":%llu,\"candidate_8192_zero_calls\":%llu,\"hardware_used\":false}\n",(unsigned long long)cases,(unsigned long long)total_accepted,(unsigned long long)total_short,(unsigned long long)total_returned,(unsigned long long)payload_zero_calls[0],(unsigned long long)payload_zero_calls[1]);
 return 0;
}
'''
(ROOT/'tx_zero_cache_harness.c').write_text(prefix+globals_c+pack(old,'baseline_pack')+pack(new,'cache_pack')+main,encoding='utf-8',newline='\n')
print('generated actual pack-body C harness')
