#ifndef VENDOR_RF_UE_TX_CAPTURE_H
#define VENDOR_RF_UE_TX_CAPTURE_H
/* Bounded diagnostic for a private adapter, no lower/main/protocol change.
 * First 16 nonzero SISO writes, <=65536 complex samples each. Input and
 * scaled data are copied only AFTER the existing lower write has returned.
 * No scan, disk I/O, printf, allocation, or blocking lock in the writer hook.
 * Export runs at normal process exit only; missing files mean incomplete capture.
 * Detection uses one OR in the already existing multiply/saturate loop.
 * A copied write does not prove NIC submission, airtime, or gNB reception.
 */
#include <stdatomic.h>
#include <dlfcn.h>
static int (*utxc_nic_watch)(uint64_t,unsigned);
#include <sys/syscall.h>
#include <sys/resource.h>
#include <errno.h>
enum { UTXC_MAX_RECORDS=16, UTXC_MAX_SAMPLES=65536 };
struct utxc_record {
  uint64_t oai_timestamp, hardware_timestamp;
  unsigned nsamps;
  int cc, flags, lower_return, nic_target_id;
  _Atomic unsigned ready;
  int16_t input[UTXC_MAX_SAMPLES*2], scaled[UTXC_MAX_SAMPLES*2];
};
static struct utxc_record *utxc_records;
static unsigned utxc_produced; /* sole OAI RF writer */
static _Atomic unsigned utxc_active;
static int utxc_dirfd=-1;

static int utxc_write_all(int fd,const void *buf,size_t len) {
  while(len) {
    ssize_t n=write(fd,buf,len);
    if(n<0 && errno==EINTR)continue;
    if(n<=0)return -1;
    buf=(const char*)buf+n;len-=(size_t)n;
  }
  return 0;
}
static void utxc_save(const char *name,const void *buf,size_t bytes) {
  int fd=openat(utxc_dirfd,name,O_CREAT|O_EXCL|O_WRONLY|O_NOFOLLOW,0600);
  if(fd<0 || utxc_write_all(fd,buf,bytes))_exit(121);
  close(fd);
}
static void utxc_export(void) {
  atomic_store_explicit(&utxc_active,0,memory_order_release);
  unsigned next=0;
  while(next<UTXC_MAX_RECORDS && atomic_load_explicit(&utxc_records[next].ready,memory_order_acquire)) {
    struct utxc_record *r=&utxc_records[next];char name[80],json[1000];
    snprintf(name,sizeof(name),"write-%02u-input.iq16",next);
    utxc_save(name,r->input,4*(size_t)r->nsamps);
    snprintf(name,sizeof(name),"write-%02u-scaled.iq16",next);
    utxc_save(name,r->scaled,4*(size_t)r->nsamps);
    int n=snprintf(json,sizeof(json),"{\"schema\":1,\"kind\":\"ue_adapter_write\",\"id\":%u,\"oai_timestamp\":%llu,\"hardware_timestamp\":%llu,\"complex_samples\":%u,\"cc\":%d,\"antenna\":0,\"flags\":%d,\"lower_return\":%d,\"nic_target_id\":%d,\"copied_after_lower_return\":true,\"nic_or_airtime_proven\":false}\n",next,(unsigned long long)r->oai_timestamp,(unsigned long long)r->hardware_timestamp,r->nsamps,r->cc,r->flags,r->lower_return,r->nic_target_id);
    snprintf(name,sizeof(name),"write-%02u.json",next);utxc_save(name,json,(size_t)n);next++;
  }
  char json[256];int n=snprintf(json,sizeof(json),"{\"schema\":1,\"records_exported\":%u,\"max_records\":16,\"complete\":%s,\"export_at_normal_exit\":true}\n",next,next==UTXC_MAX_RECORDS?"true":"false");
  utxc_save("capture-completion.json",json,(size_t)n);
  close(utxc_dirfd);
}
static void utxc_init(void) {
  const char *path=getenv("DPDKRF_UE_TX_CAPTURE_DIR");
  if(!path || !*path)return;
  const char *prefix="/home/kong/fix_oran/hardware_migration_20261113/private/";
  AssertFatal(!strncmp(path,prefix,strlen(prefix)) && !strstr(path,"/../") && !strstr(path,"/./"),"UE TX capture path is outside private root\n");
  const char *nic_path=getenv("DPDKRF_UE_NIC_CAPTURE_DIR");
  if(nic_path && *nic_path) {
    utxc_nic_watch=(int (*)(uint64_t,unsigned))dlsym(RTLD_DEFAULT,"dpdkrf_nic_tx_watch");
    AssertFatal(utxc_nic_watch,"Requested NIC capture lower API missing\n");
  }
  utxc_dirfd=open(path,O_RDONLY|O_DIRECTORY|O_NOFOLLOW);
  struct stat st;
  AssertFatal(utxc_dirfd>=0 && !fstat(utxc_dirfd,&st) && !(st.st_mode&077) && st.st_uid==geteuid(),"UE TX capture needs an existing private0700 directory\n");
  utxc_records=calloc(UTXC_MAX_RECORDS,sizeof(*utxc_records));
  AssertFatal(utxc_records,"UE TX capture allocation failed\n");
  for(size_t n=0;n<UTXC_MAX_RECORDS*sizeof(*utxc_records);n+=4096)
    ((volatile unsigned char*)utxc_records)[n]=0;
  AssertFatal(!atexit(utxc_export),"UE TX capture exit handler failed\n");
  atomic_store_explicit(&utxc_active,1,memory_order_release);
}
static int utxc_wanted(unsigned nsamps,int cc) {
  return cc==1 && nsamps<=UTXC_MAX_SAMPLES && utxc_produced<UTXC_MAX_RECORDS &&
    atomic_load_explicit(&utxc_active,memory_order_relaxed);
}
static void utxc_copy(const int16_t *input,const int16_t *scaled,unsigned nsamps,
                      uint64_t oai_ts,uint64_t hardware_ts,int cc,int flags,int result) {
  if(utxc_produced>=UTXC_MAX_RECORDS)return;
  struct utxc_record *r=&utxc_records[utxc_produced];
  r->nic_target_id=utxc_nic_watch?utxc_nic_watch(hardware_ts,nsamps):-1;
  r->oai_timestamp=oai_ts;r->hardware_timestamp=hardware_ts;r->nsamps=nsamps;
  r->cc=cc;r->flags=flags;r->lower_return=result;
  memcpy(r->input,input,4*(size_t)nsamps);memcpy(r->scaled,scaled,4*(size_t)nsamps);
  atomic_store_explicit(&r->ready,1,memory_order_release);utxc_produced++;
}
#endif
