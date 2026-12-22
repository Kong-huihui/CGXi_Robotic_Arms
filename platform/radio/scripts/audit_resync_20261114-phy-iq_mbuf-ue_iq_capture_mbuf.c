/* Bounded bank0 raw capture using the unchanged owned lower driver.
 * No upper-layer TX writes: lower driver sends zero-IQ return packets.
 * This is NOT proof of disabled RF TX/LO leakage. No reset/flash/calibration.
 * Plan table is generated from the audited fixed rf_channel_plan.py. */
#define _GNU_SOURCE
#include <rte_eal.h>
#include <rte_ethdev.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <sched.h>
#include <math.h>
#include <time.h>
#include <sys/stat.h>
#include "dpdkrf_lib.h"
#include "OAI_IF/dpdkrf_if.h"
#include "vendor_rf_ue_rx_generation.h"
#include "iq_probe_plan.h"
#include "raw_mbuf_evidence.h"
extern int32_t gDpdkBufRx[4][FRAME_SAMPLE_NUM];
extern int dpdkrf_ue_control_barrier(const char*,int64_t,int64_t,int,int,int,int,unsigned);
enum { CHUNK=30720, BLOCKS=160, CHANNELS=2, QPER=32 };
_Static_assert(FRAME_SAMPLE_NUM==1228800 && SAMPLE_PER_PACKAGE==960,"sealed rate1 layout");
static double now(void) { struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec/1e9; }
static void bounded_exit(int sig) { (void)sig;_exit(124); }
static void ringcopy(int32_t *out,const int32_t *ring,uint64_t ts,unsigned n) {
 unsigned pos=ts%FRAME_SAMPLE_NUM,part=n<FRAME_SAMPLE_NUM-pos?n:FRAME_SAMPLE_NUM-pos;
 memcpy(out,ring+pos,part*4);if(part<n)memcpy(out+part,ring,(n-part)*4);
}
static uint64_t newest(void) {
 uint64_t best=0;
 for(unsigned i=0;i<UE_RXGEN_SLOTS;i++) {
  ue_rxgen_snapshot s=ue_rxgen_take_snapshot(i);
  if(s.first_version==s.last_version && !(s.last_version&1) && s.q_plus_one>best)best=s.q_plus_one;
 }
 return best; /* zero: none; otherwise largest complete absolute packet + 1 */
}
static int wait_until(uint64_t complete_plus_one) {
 double until=now()+2.;
 while(newest()<complete_plus_one) {if(now()>until)return -1;usleep(10);}
 return 0;
}
static int save_maps(void) {
 FILE *in=fopen("/proc/self/maps","r"),*out=fopen("mapped-libraries.txt","wx");
 if(!in||!out)return -1;
 char line[8192];while(fgets(line,sizeof(line),in))if(strstr(line,".so"))fputs(line,out);
 int bad=ferror(in)||ferror(out);fclose(in);if(fclose(out))bad=1;return bad?-1:0;
}
static int selftest(void) {
 int32_t *ring=malloc((size_t)FRAME_SAMPLE_NUM*4),*out=malloc(CHUNK*4);
 if(!ring||!out)return 90;
 for(unsigned i=0;i<FRAME_SAMPLE_NUM;i++)ring[i]=(int32_t)i;
 const uint64_t ts[]={0,FRAME_SAMPLE_NUM-CHUNK,FRAME_SAMPLE_NUM-1000,UINT64_C(10883112960000),UINT64_C(1)<<43};
 for(unsigned c=0;c<sizeof(ts)/sizeof(ts[0]);c++) {
  ringcopy(out,ring,ts[c],CHUNK);
  for(unsigned i=0;i<CHUNK;i++)if(out[i]!=(int32_t)((ts[c]+i)%FRAME_SAMPLE_NUM))return 91;
 }
 ue_rxgen_snapshot a={2,12346,2},b=a;
 if(ue_rxgen_classify(12345,a,b)!=UE_RXGEN_FRESH)return 92;
 b.first_version=b.last_version=4;if(ue_rxgen_classify(12345,a,b)!=UE_RXGEN_CHANGED)return 93;
 a=(ue_rxgen_snapshot){2,12345,2};if(ue_rxgen_classify(12345,a,a)!=UE_RXGEN_STALE)return 94;
 a=(ue_rxgen_snapshot){2,12347,2};if(ue_rxgen_classify(12345,a,a)!=UE_RXGEN_FUTURE)return 95;
 a=(ue_rxgen_snapshot){0,0,0};if(ue_rxgen_classify(12345,a,a)!=UE_RXGEN_MISSING)return 96;
 free(ring);free(out);puts("IQ_SELFTEST passed ring wrap, large timestamp, missing/stale/future/changed; no EAL/RF");return 0;
}
int main(int argc,char **argv) {
 if(argc==2&&!strcmp(argv[1],"--self-test"))return selftest();
 if(argc==2&&!strcmp(argv[1],"--self-test-mbuf"))return mbe_selftest();
 bool raw_mbuf=argc>4&&!strcmp(argv[3],"--raw-mbuf-evidence");
 int separator=raw_mbuf?4:3;
 if(argc<separator+2||strcmp(argv[1],"--rf-plan")||strcmp(argv[separator],"--")) {
  fprintf(stderr,"usage: capture --rf-plan FIXED_NAME [--raw-mbuf-evidence] -- EAL_ARGS\n");return 64;
 }
 const struct iq_fixed_plan *plan=NULL;
 for(unsigned i=0;i<sizeof(iq_fixed_plans)/sizeof(iq_fixed_plans[0]);i++)if(!strcmp(argv[2],iq_fixed_plans[i].name))plan=&iq_fixed_plans[i];
 if(!plan)return 65;
 setvbuf(stdout,NULL,_IONBF,0);umask(0077);
 signal(SIGALRM,bounded_exit);alarm(25);
 /* Must precede lower initialization. These are process-local choices. */
 setenv("DPDKRF_UE_CTRL_RELIABLE","1",1);
 setenv("DPDKRF_UE_RX_GENERATION_DIAG","1",1);
 unsetenv("DPDKRF_UE_ALIGNED_TX_LAYOUT");
 int32_t *data[CHANNELS];
 for(int c=0;c<CHANNELS;c++) {
  if(posix_memalign((void**)&data[c],64,(size_t)CHUNK*BLOCKS*4))return 66;
  memset(data[c],0,(size_t)CHUNK*BLOCKS*4); /* prefault before receive starts */
 }
 unsigned char valid[BLOCKS][QPER];memset(valid,0,sizeof(valid));
 uint64_t categories[UE_RXGEN_CATEGORIES]={0};
 mbe_prepare(raw_mbuf);
 argv[separator]=argv[0];if(rte_eal_init(argc-separator,argv+separator)<0)return 67;
 cpu_set_t cpus;CPU_ZERO(&cpus);CPU_SET(3,&cpus);
 if(sched_setaffinity(0,sizeof(cpus),&cpus))return 68;
 if(save_maps())return 69;
 printf("IQ_PROBE_PLAN name=%s nominal_hz=%" PRId64 " channel_mhz=%u prbs=%u sample_rate=122880000 duration_ms=40 logical_bank=0 channels=0,1 tx=zeros_no_UL_write helper_sha=%s\n",plan->name,plan->hz,plan->mhz,plan->prbs,IQ_PLAN_HELPER_SHA);
 /* SISO1 is the real driver layout. Bank0 always copies both wire channels;
  * the existing generation hooks enclose both memcpy operations. */
 dpdk_device_start(4,12,5000,1,1,1,0);
 trx_dpdkrf_setFreq(plan->hz,plan->hz,0);
 trx_dpdkrf_gainTx(0,0,0,0,0);
 trx_dpdkrf_gainRx(30,30,30,30,0);
 trx_dpdkrf_setTrigPara(0,0,0,0,0,0);
 if(dpdkrf_ue_control_barrier("iq_probe",plan->hz,plan->hz,1,30,0,31,5000))return 70;
 if(!ue_rxgen_enabled)return 71;
 if(mbe_install())return 80;
 if(wait_until(1))return 72;
 const uint64_t initial=newest(), firstq=((initial/QPER)+2)*QPER,first=firstq*SAMPLE_PER_PACKAGE;
 mbe_arm(firstq);
 struct rte_eth_stats before[2],after[2];
 for(int p=0;p<2;p++)if(rte_eth_stats_get(p,&before[p]))return 73;
 double started=now();
 for(int b=0;b<BLOCKS;b++) {
  uint64_t q=firstq+(uint64_t)b*QPER;
  if(wait_until(q+QPER))return 74;
  ue_rxgen_snapshot snaps[QPER];for(unsigned i=0;i<QPER;i++)snaps[i]=ue_rxgen_take_snapshot(q+i);
  atomic_thread_fence(memory_order_seq_cst);
  for(int c=0;c<CHANNELS;c++)ringcopy(data[c]+(size_t)b*CHUNK,gDpdkBufRx[c],q*SAMPLE_PER_PACKAGE,CHUNK);
  atomic_thread_fence(memory_order_seq_cst);
  for(unsigned i=0;i<QPER;i++) {
   enum ue_rxgen_category cat=ue_rxgen_classify(q+i,snaps[i],ue_rxgen_take_snapshot(q+i));
   categories[cat]++;valid[b][i]=(unsigned char)(cat==UE_RXGEN_FRESH);
  }
 }
 double duration=now()-started;
 mbe_disarm();
 for(int p=0;p<2;p++)if(rte_eth_stats_get(p,&after[p]))return 75;
 /* All output follows complete bounded capture. Partial/invalid packets are
  * explicitly masked; never infer missing samples are real zero-IQ input. */
 FILE *vf=fopen("packet-validity.u8","wbx");if(!vf||fwrite(valid,1,sizeof(valid),vf)!=sizeof(valid)||fclose(vf))return 76;
 for(int c=0;c<CHANNELS;c++) {
  char path[40];snprintf(path,sizeof(path),"rx-channel-%d.iq16",c);
  FILE *f=fopen(path,"wbx");if(!f||fwrite(data[c],4,(size_t)CHUNK*BLOCKS,f)!=(size_t)CHUNK*BLOCKS||fclose(f))return 77;
 }
 if(mbe_dump(data,&valid[0][0],firstq))return 81;
 FILE *meta=fopen("capture.json","wx");if(!meta)return 78;
 fprintf(meta,"{\"schema\":1,\"plan\":\"%s\",\"nominal_hz\":%" PRId64 ",\"channel_mhz\":%u,\"sample_rate\":122880000,\"channels\":[0,1],\"first_sample\":%" PRIu64 ",\"samples_per_channel\":%u,\"packet_samples\":960,\"validity_order\":\"packet_chronological_shared_by_both_channels\",\"capture_wall_seconds\":%.9f,\"categories\":{\"fresh\":%" PRIu64 ",\"missing\":%" PRIu64 ",\"stale\":%" PRIu64 ",\"future\":%" PRIu64 ",\"writing\":%" PRIu64 ",\"changed\":%" PRIu64 "},\"physical_ports\":[",plan->name,plan->hz,plan->mhz,first,CHUNK*BLOCKS,duration,categories[0],categories[1],categories[2],categories[3],categories[4],categories[5]);
 for(int p=0;p<2;p++)fprintf(meta,"%s{\"port\":%d,\"rx_packets\":%" PRIu64 ",\"tx_packets\":%" PRIu64 ",\"imissed\":%" PRIu64 ",\"ierrors\":%" PRIu64 ",\"no_mbuf\":%" PRIu64 "}",p?",":"",p,after[p].ipackets-before[p].ipackets,after[p].opackets-before[p].opackets,after[p].imissed-before[p].imissed,after[p].ierrors-before[p].ierrors,after[p].rx_nombuf-before[p].rx_nombuf);
 fprintf(meta,"],\"raw_no_digital_shift\":true,\"control_state_verified\":true,\"tx_policy\":\"lower_zero_IQ_return_packets_no_upper_layer_write\",\"physical_RF_TX_off_proven\":false}\n");
 if(fclose(meta))return 79;
 printf("IQ_CAPTURE_COMPLETE first_sample=%" PRIu64 " samples=%u fresh=%" PRIu64 " expected_packets=%u wall_seconds=%.6f\n",first,CHUNK*BLOCKS,categories[0],BLOCKS*QPER,duration);
 /* Freshness is host-ring provenance, not RF-quality certification. */
 alarm(0);fflush(NULL);return categories[0]==BLOCKS*QPER?0:2;
}
