/* REVIEW CANDIDATE ONLY: include in nr_dlsch_decoding.c once. No ABI changes.
 * Default off. First RV0 only; copies after final online CRC/zero-PDU decision.
 * Enabling requires separate own-main/source/loaded-lib identity gates.
 * Output is PRIVATE diagnostic data. A collector writes explicit JSON and LE16,
 * never struct bytes. finalize_capture.py adds payload SHA after radio shutdown.
 */
#ifndef NR_PRIVATE_LLR_CAPTURE_H
#define NR_PRIVATE_LLR_CAPTURE_H
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <pthread.h>
#include <sched.h>
#include <sys/stat.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <time.h>
#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error Capture format is little endian only
#endif
#define PLC_G_MAX 400000u
#define PLC_QUEUE 4u
#define PLC_CB_MAX 32u
#define PLC_FIELDS(X) \
 X(G) X(A) X(BG) X(C) X(K) X(Z) X(F) X(Qm) X(layers) X(mcs) X(mcs_table) \
 X(target_code_rate_x10) X(nb_rb) X(rb_start) X(symbol_start) X(symbol_count) \
 X(dmrs_mask) X(dmrs_cdm_groups) X(tbslbrm) X(max_iterations) X(first_rE2) \
 X(frame) X(slot) X(rnti) X(harq_pid) X(cw) X(feedback_k1) X(DLround) \
 X(first_rx) X(rv) X(input_shift) X(online_processed_segments)
typedef struct {
#define PLC_DECLARE(n) uint32_t n;
  PLC_FIELDS(PLC_DECLARE)
#undef PLC_DECLARE
  uint32_t E[PLC_CB_MAX],R[PLC_CB_MAX];
  bool completed[PLC_CB_MAX],clear_soft_history,online_tb_crc_ok,online_zero_pdu_rejected;
  bool accepted;
} plc_metadata_t;
typedef struct {
  atomic_uint state; /* 0 free,1 reserved,2 ready; no wait in producer */
  plc_metadata_t meta;
  uint64_t started_ns,copied_ns;
  unsigned id;
  int16_t *llr;
} plc_slot_t;
static struct {
  atomic_uint enabled,stop,sequence,quota[6],full,invalid,quota_skips,written,io_errors,collector_ready;
  plc_slot_t slots[PLC_QUEUE];
  pthread_t thread;
  int dirfd;
  bool thread_started;
} plc_state;
static uint64_t plc_now(void)
{struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000u+t.tv_nsec;}
static bool plc_write_all(int fd,const void *p,size_t n)
{
  const uint8_t *b=p;
  while(n){ssize_t k=write(fd,b,n);if(k<0&&errno==EINTR)continue;if(k<=0)return false;b+=k;n-=k;}
  return true;
}
static bool plc_save(plc_slot_t *slot)
{
  char leaf[80];snprintf(leaf,sizeof(leaf),"record-%03u.llr16",slot->id);
  int fd=openat(plc_state.dirfd,leaf,O_CREAT|O_EXCL|O_WRONLY|O_NOFOLLOW|O_CLOEXEC,0600);
  if(fd<0)return false;
  bool okay=plc_write_all(fd,slot->llr,2u*slot->meta.G);if(close(fd))okay=false;
  if(!okay)return false;
  snprintf(leaf,sizeof(leaf),"record-%03u.raw.json",slot->id);
  fd=openat(plc_state.dirfd,leaf,O_CREAT|O_EXCL|O_WRONLY|O_NOFOLLOW|O_CLOEXEC,0600);
  if(fd<0)return false;
  FILE *f=fdopen(fd,"w");if(!f){close(fd);return false;}
  plc_metadata_t *m=&slot->meta;
  fprintf(f,"{\"format\":\"oai-llr-rv0-draft-v1\",\"record_id\":\"record-%03u\",\"llr_file\":\"record-%03u.llr16\",\"input_domain\":\"post_unscrambling_pre_deinterleave_int16_le\",",slot->id,slot->id);
#define PLC_JSON(n) fprintf(f,"\"" #n "\":%u,",m->n);
  PLC_FIELDS(PLC_JSON)
#undef PLC_JSON
  fprintf(f,"\"clear_soft_history\":true,\"decoder_return\":0,\"all_tasks_joined\":true,\"online_tb_crc_ok\":%s,\"online_zero_pdu_rejected\":%s,\"online_accepted\":%s,\"llr_bytes\":%u,\"copy_start_monotonic_ns\":%llu,\"copy_end_monotonic_ns\":%llu,\"instrumented_ACK_timing\":true,\"online_decode_success\":[",
      m->online_tb_crc_ok?"true":"false",m->online_zero_pdu_rejected?"true":"false",m->accepted?"true":"false",2*m->G,(unsigned long long)slot->started_ns,(unsigned long long)slot->copied_ns);
  for(unsigned r=0;r<m->C;r++)fprintf(f,"%s%s",r?",":"",m->completed[r]?"true":"false");
  fprintf(f,"],\"segments\":[");unsigned off=0;
  for(unsigned r=0;r<m->C;r++){fprintf(f,"%s{\"r\":%u,\"E\":%u,\"R\":%u,\"llr_offset\":%u}",r?",":"",r,m->E[r],m->R[r],off);off+=m->E[r];}
  fprintf(f,"]}\n");okay=!ferror(f);if(fclose(f))okay=false;return okay;
}
static void *plc_collect(void *unused)
{
  (void)unused;uint64_t stopping=0;
  if(setpriority(PRIO_PROCESS,(id_t)syscall(SYS_gettid),19)){atomic_store(&plc_state.collector_ready,2);return NULL;}
  atomic_store(&plc_state.collector_ready,1);
  while(1){
    unsigned busy=0;
    for(unsigned i=0;i<PLC_QUEUE;i++){
      unsigned state=atomic_load_explicit(&plc_state.slots[i].state,memory_order_acquire);
      if(state)busy++;
      if(state!=2)continue;
      bool ok=plc_save(&plc_state.slots[i]);
      atomic_fetch_add_explicit(ok?&plc_state.written:&plc_state.io_errors,1,memory_order_relaxed);
      atomic_store_explicit(&plc_state.slots[i].state,0,memory_order_release);
    }
    if(atomic_load_explicit(&plc_state.stop,memory_order_relaxed)){
      if(!stopping)stopping=plc_now();
      if(!busy||plc_now()-stopping>500000000u)break;
    }
    struct timespec wait={.tv_nsec=10000000};nanosleep(&wait,NULL);
  }
  return NULL;
}
static void plc_finish(void)
{
  if(!plc_state.thread_started)return;
  atomic_store_explicit(&plc_state.enabled,0,memory_order_release);
  atomic_store_explicit(&plc_state.stop,1,memory_order_relaxed);
  pthread_join(plc_state.thread,NULL);
  unsigned pending=0;for(unsigned i=0;i<PLC_QUEUE;i++)pending+=atomic_load(&plc_state.slots[i].state)!=0;
  int fd=openat(plc_state.dirfd,"summary.json",O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
  if(fd>=0){dprintf(fd,"{\"reserved\":%u,\"written\":%u,\"queue_full\":%u,\"invalid\":%u,\"quota_skips\":%u,\"io_errors\":%u,\"pending\":%u,\"max_records\":12,\"max_llr_bytes\":9600000,\"collector_cpu\":12,\"collector_policy\":\"SCHED_OTHER\",\"sampling\":\"first_two_of_each_mcs_outcome; deterministic and biased\"}\n",atomic_load(&plc_state.sequence),atomic_load(&plc_state.written),atomic_load(&plc_state.full),atomic_load(&plc_state.invalid),atomic_load(&plc_state.quota_skips),atomic_load(&plc_state.io_errors),pending);close(fd);}
  /* Do not free buffers here: a terminating radio worker might still be in copy.
   * Process teardown owns this bounded allocation. A pending slot is reported.
   */
  plc_state.thread_started=false;
}
static bool plc_begin(const char *directory)
{
  if(plc_state.thread_started||!directory)return false;
  int fd=open(directory,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
  struct stat st;if(fd<0)return false;
  if(fstat(fd,&st)||st.st_uid!=geteuid()||(st.st_mode&0777)!=0700){close(fd);return false;}
  plc_state.dirfd=fd;
  if(!atomic_is_lock_free(&plc_state.enabled)||!atomic_is_lock_free(&plc_state.slots[0].state)){close(fd);return false;}
  for(unsigned i=0;i<PLC_QUEUE;i++){
    plc_state.slots[i].llr=calloc(PLC_G_MAX,sizeof(int16_t));if(!plc_state.slots[i].llr)goto init_failed;
    volatile uint8_t *p=(volatile uint8_t*)plc_state.slots[i].llr;
    for(unsigned k=0;k<2*PLC_G_MAX;k+=4096)p[k]=0;
  }
  pthread_attr_t attr;pthread_attr_init(&attr);
  struct sched_param sched={.sched_priority=0};cpu_set_t cpus;CPU_ZERO(&cpus);CPU_SET(12,&cpus);
  int err=pthread_attr_setinheritsched(&attr,PTHREAD_EXPLICIT_SCHED);
  err|=pthread_attr_setschedpolicy(&attr,SCHED_OTHER);err|=pthread_attr_setschedparam(&attr,&sched);
  err|=pthread_attr_setaffinity_np(&attr,sizeof(cpus),&cpus);
  if(!err)err=pthread_create(&plc_state.thread,&attr,plc_collect,NULL);
  pthread_attr_destroy(&attr);if(err)goto init_failed;
  plc_state.thread_started=true;
  for(unsigned i=0;i<100&&!atomic_load(&plc_state.collector_ready);i++){struct timespec wait={.tv_nsec=10000000};nanosleep(&wait,NULL);}
  if(atomic_load(&plc_state.collector_ready)!=1){atomic_store(&plc_state.stop,1);pthread_join(plc_state.thread,NULL);plc_state.thread_started=false;goto init_failed;}
  atomic_store_explicit(&plc_state.enabled,1,memory_order_release);return true;
init_failed:
  for(unsigned i=0;i<PLC_QUEUE;i++){free(plc_state.slots[i].llr);plc_state.slots[i].llr=NULL;}
  close(fd);return false;
}
/* RT producer: exactly four slot CAS attempts, at most two quota CAS attempts,
 * bounded metadata+LLR copy; no allocation, IO, hash, mutex, sleeps or retries.
 */
static void plc_offer(const plc_metadata_t *m,const int16_t *llr)
{
  if(!atomic_load_explicit(&plc_state.enabled,memory_order_relaxed))return;
  unsigned done=0;uint64_t sum=0;for(unsigned r=0;r<m->C&&r<PLC_CB_MAX;r++){done+=m->completed[r];sum+=m->E[r];}
  if(!llr||m->G<6||m->G>PLC_G_MAX||m->C<1||m->C>PLC_CB_MAX||m->mcs<19||m->mcs>21||m->mcs_table||m->Qm!=6||m->layers!=1||m->rv||m->first_rx!=1||!m->clear_soft_history||m->input_shift||sum!=m->G||done!=m->online_processed_segments){atomic_fetch_add_explicit(&plc_state.invalid,1,memory_order_relaxed);return;}
  unsigned bucket=(m->mcs-19)*2+(m->accepted?1:0);
  if(atomic_load_explicit(&plc_state.quota[bucket],memory_order_relaxed)>=2){atomic_fetch_add_explicit(&plc_state.quota_skips,1,memory_order_relaxed);return;}
  plc_slot_t *target=NULL;
  for(unsigned i=0;i<PLC_QUEUE;i++){unsigned expect=0;if(atomic_compare_exchange_strong_explicit(&plc_state.slots[i].state,&expect,1,memory_order_acquire,memory_order_relaxed)){target=&plc_state.slots[i];break;}}
  if(!target){atomic_fetch_add_explicit(&plc_state.full,1,memory_order_relaxed);return;}
  bool reserved=false;unsigned q=atomic_load_explicit(&plc_state.quota[bucket],memory_order_relaxed);
  for(unsigned i=0;i<2&&q<2;i++)if(atomic_compare_exchange_strong_explicit(&plc_state.quota[bucket],&q,q+1,memory_order_relaxed,memory_order_relaxed)){reserved=true;break;}
  if(!reserved){atomic_store_explicit(&target->state,0,memory_order_release);atomic_fetch_add_explicit(&plc_state.quota_skips,1,memory_order_relaxed);return;}
  target->started_ns=plc_now();target->meta=*m;target->id=atomic_fetch_add_explicit(&plc_state.sequence,1,memory_order_relaxed);
  if(target->id==11)atomic_store_explicit(&plc_state.enabled,0,memory_order_relaxed);
  memcpy(target->llr,llr,2u*m->G);target->copied_ns=plc_now();
  atomic_store_explicit(&target->state,2,memory_order_release);
}
#ifndef PLC_EXPLICIT_TEST_INIT
__attribute__((constructor)) static void plc_auto_init(void)
{
  const char *enable=getenv("OAI_PRIVATE_LLR_CAPTURE");
  if(!enable||strcmp(enable,"1"))return;
  const char *shift=getenv("DPDKRF_LDPC_INPUT_SHIFT");
  if((shift&&strcmp(shift,"0"))||!plc_begin(getenv("OAI_PRIVATE_LLR_DIR"))){fprintf(stderr,"PRIVATE_LLR_STATUS ready=0\n");return;}
  atexit(plc_finish);fprintf(stderr,"PRIVATE_LLR_STATUS ready=1 max_records=12 collector_cpu=12 policy=OTHER copy_after_final_crc=1\n");
}
#endif
#endif
