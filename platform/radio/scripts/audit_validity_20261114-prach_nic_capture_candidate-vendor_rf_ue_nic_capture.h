#ifndef VENDOR_RF_UE_NIC_CAPTURE_H
#define VENDOR_RF_UE_NIC_CAPTURE_H
/* Include once in private dpdkrf_lib.c. Bounded host NIC observations only.
 * No payload/SN/control change. First16 registered writes x8 sample points.
 * No allocation, scan, printf, lock or file I/O in the polling callback.
 */
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <errno.h>
enum { NCTX_TARGETS=16,NCTX_POINTS=8,NCTX_PACKETS=128,NCTX_WIRE_MAX=8256 };
struct nctx_target { uint64_t timestamp; unsigned samples; };
struct nctx_packet {
 uint64_t sequence,target_timestamp;
 unsigned target_id,target_samples,point_mask,len,segment_len,segments,ring_offset,logical_port,physical_port;
 int delay;
 unsigned batch_index,batch_requested,batch_accepted;
 _Atomic unsigned ready;
 unsigned char wire[NCTX_WIRE_MAX];
};
static struct nctx_target nctx_targets[NCTX_TARGETS];
static struct nctx_packet *nctx_packets;
static _Atomic unsigned nctx_count,nctx_enabled;
static unsigned nctx_packet_count,nctx_cursor,nctx_masks[NCTX_TARGETS]; /* poll-owned */
static int nctx_dirfd=-1;
static int nctx_write_all(int fd,const void *p,size_t bytes) {
 while(bytes) { ssize_t n=write(fd,p,bytes);if(n<0&&errno==EINTR)continue;
  if(n<=0)return -1;p=(const char*)p+n;bytes-=(size_t)n; }
 return 0;
}
static void nctx_save(const char *name,const void *p,size_t bytes) {
 int fd=openat(nctx_dirfd,name,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);
 if(fd<0 || nctx_write_all(fd,p,bytes))_exit(125);
 close(fd);
}
static void nctx_export(void) {
 atomic_store_explicit(&nctx_enabled,0,memory_order_release);
 unsigned nt=atomic_load_explicit(&nctx_count,memory_order_acquire),done=0;
 char json[2400],name[80];
 for(unsigned i=0;i<nt;i++) {
  struct nctx_target *t=&nctx_targets[i];
  int n=snprintf(json,sizeof(json),"{\"schema\":1,\"target_id\":%u,\"hardware_timestamp\":%llu,\"complex_samples\":%u}\n",i,(unsigned long long)t->timestamp,t->samples);
  snprintf(name,sizeof(name),"target-%02u.json",i);nctx_save(name,json,(size_t)n);
 }
 /* Only ready packets are immutable; an in-flight submission is never called accepted. */
 for(unsigned i=0;i<NCTX_PACKETS;i++) {
  struct nctx_packet *p=&nctx_packets[i];
  if(atomic_load_explicit(&p->ready,memory_order_acquire)!=2)continue;
  snprintf(name,sizeof(name),"packet-%03u.bin",i);nctx_save(name,p->wire,p->len);
  int n=snprintf(json,sizeof(json),"{\"schema\":1,\"packet_id\":%u,\"target_id\":%u,\"target_hardware_timestamp\":%llu,\"target_samples\":%u,\"sequence_absolute\":%llu,\"wire_sequence_bits\":16,\"point_mask\":%u,\"packet_len\":%u,\"segment_len\":%u,\"segments\":%u,\"ring_offset\":%u,\"logical_port\":%u,\"physical_port\":%u,\"delay_samples\":%d,\"batch_index\":%u,\"batch_requested\":%u,\"batch_accepted\":%u,\"driver_accepted\":%s,\"airtime_proven\":false}\n",i,p->target_id,(unsigned long long)p->target_timestamp,p->target_samples,(unsigned long long)p->sequence,p->point_mask,p->len,p->segment_len,p->segments,p->ring_offset,p->logical_port,p->physical_port,p->delay,p->batch_index,p->batch_requested,p->batch_accepted,p->batch_index<p->batch_accepted?"true":"false");
  snprintf(name,sizeof(name),"packet-%03u.json",i);nctx_save(name,json,(size_t)n);done++;
 }
 int n=snprintf(json,sizeof(json),"{\"schema\":1,\"targets_exported\":%u,\"packets_exported\":%u,\"max_targets\":16,\"max_packets\":128,\"export_at_normal_exit\":true,\"airtime_proven\":false}\n",nt,done);
 nctx_save("nic-capture-completion.json",json,(size_t)n);close(nctx_dirfd);
}
__attribute__((constructor)) static void nctx_init(void) {
 const char *path=getenv("DPDKRF_UE_NIC_CAPTURE_DIR");if(!path||!*path)return;
 const char *prefix="/home/kong/fix_oran/hardware_migration_20261113/private/";
 if(strncmp(path,prefix,strlen(prefix))||strstr(path,"/../")||strstr(path,"/./"))_exit(124);
 nctx_dirfd=open(path,O_RDONLY|O_DIRECTORY|O_NOFOLLOW);struct stat st;
 if(nctx_dirfd<0||fstat(nctx_dirfd,&st)||(st.st_mode&077)||st.st_uid!=geteuid())_exit(124);
 nctx_packets=calloc(NCTX_PACKETS,sizeof(*nctx_packets));if(!nctx_packets)_exit(124);
 for(size_t i=0;i<NCTX_PACKETS*sizeof(*nctx_packets);i+=4096)((volatile unsigned char*)nctx_packets)[i]=0;
 if(atexit(nctx_export))_exit(124);
 atomic_store_explicit(&nctx_enabled,1,memory_order_release);
}
/* One RF writer publishes targets. It invokes this only after original lower
 * write returned. A target already passed at packet arrival stays uncaptured. */
int dpdkrf_nic_tx_watch(uint64_t ts,unsigned samples) {
 if(!atomic_load_explicit(&nctx_enabled,memory_order_relaxed)||!samples||samples>65536)return -1;
 unsigned i=atomic_load_explicit(&nctx_count,memory_order_relaxed);if(i>=NCTX_TARGETS)return -1;
 nctx_targets[i]=(struct nctx_target){.timestamp=ts,.samples=samples};
 atomic_store_explicit(&nctx_count,i+1,memory_order_release);return (int)i;
}
static int nctx_packet(const void *wire,unsigned len,unsigned seglen,unsigned segs,
                       uint64_t q,unsigned ring,unsigned logical,unsigned physical,int delay,unsigned mm) {
 if(!atomic_load_explicit(&nctx_enabled,memory_order_relaxed)||logical||mm!=960||delay<0||
    len> NCTX_WIRE_MAX ||len<7730||segs!=1||seglen<len||q>(UINT64_MAX-960)/960)return -1;
 unsigned nt=atomic_load_explicit(&nctx_count,memory_order_acquire);
 uint64_t lo=q*960,hi=lo+960;
 while(nctx_cursor<nt) {
  struct nctx_target *t=&nctx_targets[nctx_cursor];
  if(t->timestamp<(unsigned)delay)return -1;
  uint64_t start=t->timestamp-(unsigned)delay;
  if(lo>=start+t->samples){nctx_cursor++;continue;}
  if(hi<=start)return -1;
  unsigned mask=0;
  for(unsigned j=0;j<NCTX_POINTS;j++) {
   uint64_t point=start+(uint64_t)(t->samples-1)*j/(NCTX_POINTS-1);
   if(lo<=point&&point<hi&&!(nctx_masks[nctx_cursor]&(1u<<j)))mask|=1u<<j;
  }
  if(!mask||nctx_packet_count>=NCTX_PACKETS)return -1;
  unsigned id=nctx_packet_count++;struct nctx_packet *p=&nctx_packets[id];
  p->sequence=q;p->target_timestamp=t->timestamp;p->target_samples=t->samples;p->target_id=nctx_cursor;
  p->point_mask=mask;p->len=len;p->segment_len=seglen;p->segments=segs;p->ring_offset=ring;
  p->logical_port=logical;p->physical_port=physical;p->delay=delay;
  memcpy(p->wire,wire,len);nctx_masks[nctx_cursor]|=mask;
  atomic_store_explicit(&p->ready,1,memory_order_release);return (int)id;
 }
 return -1;
}
static void nctx_accept(int id,unsigned index,unsigned requested,unsigned accepted) {
 if(id<0)return;
 struct nctx_packet *p=&nctx_packets[id];p->batch_index=index;p->batch_requested=requested;p->batch_accepted=accepted;
 atomic_store_explicit(&p->ready,2,memory_order_release);
}
#endif
