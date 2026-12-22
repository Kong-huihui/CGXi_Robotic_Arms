/* Receive-only diagnostic: capture each logical two-channel bank separately.
 * TX IQ remains zero. Shared driver source and files are not modified.
 * gDevCfg.enable is changed only inside this disposable process.
 */
#include <rte_eal.h>
#include <rte_ethdev.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <math.h>
#include <string.h>
#include <time.h>
#include <sys/stat.h>
#include "dpdkrf_lib.h"
extern int64_t lastFrameIdxRx[2];
extern struct ST_DEV_CFG gDevCfg[2];
extern int32_t gDpdkBufRx[4][FRAME_SAMPLE_NUM];
extern void dpdk_device_start(int,int,int,int,int,int,int);
extern void trx_dpdkrf_gainRx(int,int,int,int,int);
extern void trx_dpdkrf_setFreq(int64_t,int64_t,int);
static double now(void) {
 struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);
 return t.tv_sec+t.tv_nsec/1e9;
}
static int wait_samples(int bank,uint64_t needed) {
 double start=now();
 while(lastFrameIdxRx[bank]<0 || (uint64_t)lastFrameIdxRx[bank]*SAMPLE_PER_PACKAGE<needed) {
  __sync_synchronize();usleep(5);
  if(now()-start>2.0) {
   fprintf(stderr,"BANK_WAIT_TIMEOUT bank=%d needed=%lu last_packet=%ld\n",bank,needed,lastFrameIdxRx[bank]);
   return -1;
  }
 }
 return 0;
}
static void ring_copy(int32_t *out,const int32_t *ring,uint64_t ts,unsigned count) {
 unsigned pos=ts%FRAME_SAMPLE_NUM;
 unsigned part=count<FRAME_SAMPLE_NUM-pos?count:FRAME_SAMPLE_NUM-pos;
 memcpy(out,ring+pos,part*4);
 if(part<count)memcpy(out+part,ring,(count-part)*4);
}
static int self_test(void) {
 int32_t *ring=malloc(FRAME_SAMPLE_NUM*4),*out=malloc(30720*4);
 if(!ring||!out)return 90;
 for(unsigned i=0;i<FRAME_SAMPLE_NUM;i++)ring[i]=(int32_t)i;
 const uint64_t cases[]={0,FRAME_SAMPLE_NUM-30720,FRAME_SAMPLE_NUM-1000,
                        FRAME_SAMPLE_NUM+960,((uint64_t)1<<40)+128};
 for(unsigned c=0;c<sizeof cases/sizeof cases[0];c++) {
  ring_copy(out,ring,cases[c],30720);
  for(unsigned i=0;i<30720;i++)if(out[i]!=(int32_t)((cases[c]+i)%FRAME_SAMPLE_NUM))return 91;
 }
 free(ring);free(out);puts("BANK_PROBE_SELF_TEST passed: boundaries, wrap, 64-bit timestamps; no EAL/RF initialization");return 0;
}
int main(int argc,char **argv) {
 if(argc==2&&!strcmp(argv[1],"--self-test"))return self_test();
 setvbuf(stdout,NULL,_IONBF,0);umask(0077);
 if(rte_eal_init(argc,argv)<0) return 1;
 dpdk_device_start(4,12,5000,1,4,1,0);
 /* All four pointers are valid; disable bank 1 before the capture warmup.
    Bank 0 carries hardware-control messages in this driver. */
 __atomic_store_n(&gDevCfg[1].enable,0,__ATOMIC_SEQ_CST);
 sleep(2);
 trx_dpdkrf_setFreq(3349380000LL,3349380000LL,0);
 trx_dpdkrf_gainRx(30,30,30,30,0);
 sleep(2);
 PC_MSG_SET_HW latest={0},*msg;int replies=0;
 while((msg=getCtrlMsg())!=NULL) {latest=*msg;replies++;}
 printf("BANK_CONTROL replies=%d tx_hz=%ld rx_hz=%ld rate=%d rxgain=%d,%d,%d,%d pa=%d,%d lna=%d,%d\n",replies,
   latest.txFreq,latest.rxFreq,latest.dataRate,latest.rxGain_dB[0],latest.rxGain_dB[1],latest.rxGain_dB[2],latest.rxGain_dB[3],
   latest.exAmp_en[0],latest.exAmp_en[1],latest.exAmp_en[2],latest.exAmp_en[3]);
 if(!replies || latest.rxFreq!=3349380000LL || latest.dataRate!=1 ||
    latest.rxGain_dB[0]!=30 || latest.rxGain_dB[1]!=30 || latest.rxGain_dB[2]!=30 || latest.rxGain_dB[3]!=30) {
  fprintf(stderr,"BANK_CONTROL_NOT_CONFIRMED\n");return 2;
 }
 const int chunk=30720,blocks=160;
 int32_t *data[2];
 for(int c=0;c<2;c++) if(posix_memalign((void**)&data[c],64,(size_t)chunk*blocks*4)) return 3;
 for(int bank=0;bank<2;bank++) {
  if(bank) {
   __atomic_store_n(&gDevCfg[0].enable,0,__ATOMIC_SEQ_CST);
   __atomic_store_n(&gDevCfg[1].enable,1,__ATOMIC_SEQ_CST);
   sleep(2); /* drain the initially queued packets; refill the 10 ms ring */
  }
  if(wait_samples(bank,1)) return 4;
  /* Align to a future 32-packet (0.25 ms) boundary. */
  const uint64_t first=((uint64_t)lastFrameIdxRx[bank]/32+2)*chunk;
  if(wait_samples(bank,first)) return 5;
  struct rte_eth_stats before[2],after[2];
  for(int p=0;p<2;p++) if(rte_eth_stats_get(p,&before[p])) return 6;
  double start=now();int64_t max_ahead_samples=0;
  for(int b=0;b<blocks;b++) {
   uint64_t ts=first+(uint64_t)b*chunk;
   if(wait_samples(bank,ts+chunk)) return 7;
   int64_t ahead=lastFrameIdxRx[bank]*SAMPLE_PER_PACKAGE-(int64_t)(ts+chunk);
   if(ahead>max_ahead_samples)max_ahead_samples=ahead;
   if(ahead>=FRAME_SAMPLE_NUM-chunk) {fprintf(stderr,"BANK_RING_OVERRUN bank=%d block=%d ahead=%ld\n",bank,b,ahead);return 8;}
   for(int c=0;c<2;c++)ring_copy(data[c]+b*chunk,gDpdkBufRx[2*bank+c],ts,chunk);
  }
  double seconds=now()-start;
  printf("BANK_CAPTURE bank=%d timestamp=%lu samples=%d channels=%d,%d max_ahead_samples=%ld\n",bank,first,chunk*blocks,2*bank,2*bank+1,max_ahead_samples);
  for(int p=0;p<2;p++) {
   if(rte_eth_stats_get(p,&after[p]))return 9;
   printf("BANK_PORT_STATS bank=%d physical_port=%d seconds=%.9f rx_packets=%lu tx_packets=%lu rx_bytes=%lu tx_bytes=%lu missed=%lu ierrors=%lu oerrors=%lu no_mbuf=%lu\n",bank,p,seconds,
     after[p].ipackets-before[p].ipackets,after[p].opackets-before[p].opackets,after[p].ibytes-before[p].ibytes,after[p].obytes-before[p].obytes,
     after[p].imissed-before[p].imissed,after[p].ierrors-before[p].ierrors,after[p].oerrors-before[p].oerrors,after[p].rx_nombuf-before[p].rx_nombuf);
  }
  for(int c=0;c<2;c++) {
   char name[32];snprintf(name,sizeof name,"rx-channel-%d.iq16",2*bank+c);
   FILE *file=fopen(name,"wbx");if(!file)return 10;
   if(fwrite(data[c],4,(size_t)chunk*blocks,file)!=(size_t)chunk*blocks)return 11;
   fclose(file);
  }
 }
 for(int c=0;c<2;c++)free(data[c]);
 return 0;
}
