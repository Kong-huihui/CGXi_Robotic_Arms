/* Bounded raw receive probe; transmit buffers stay zero, no OAI/UE attach. */
#include <rte_eal.h>
#include <rte_ethdev.h>
#include <time.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <math.h>
#include <sys/stat.h>
extern int64_t lastFrameIdxRx[2];
extern void dpdk_device_start(int,int,int,int,int,int,int);
extern void trx_dpdkrf_gainRx(int,int,int,int,int);
extern void trx_dpdkrf_setFreq(int64_t,int64_t,int);
extern int32_t trx_dpdkrf_read(uint8_t **,uint32_t,uint64_t *,int);
int main(int argc,char **argv) {
 setvbuf(stdout,NULL,_IONBF,0);umask(0077);
 if(rte_eal_init(argc,argv)<0) return 1;
 dpdk_device_start(4,12,5000,1,4,1,0);
 sleep(2);trx_dpdkrf_setFreq(3349380000LL,3349380000LL,0);
 trx_dpdkrf_gainRx(30,30,30,30,0);sleep(2);
 const int chunk=30720,blocks=160;
 int16_t *data[4];
 for(int c=0;c<4;c++) if(posix_memalign((void**)&data[c],64,chunk*blocks*4)) return 2;
 uint64_t first=0,ts=0;int discontinuities=0;
 /* OAI_IF's read waits for port 0 only. Discard its first read to learn the
    timestamp, then require both ports to have completed each capture block.
    960 is SAMPLE_PER_PACKAGE in this exact dpdkrf_v4 driver. */
 uint8_t *warmup[4];for(int c=0;c<4;c++) warmup[c]=(uint8_t*)data[c];
 if(trx_dpdkrf_read(warmup,chunk,&ts,4)!=chunk) return 8;
 const uint64_t expected_first=ts+chunk;
 struct rte_eth_stats before[2],after[2];
 for(int p=0;p<2;p++) if(rte_eth_stats_get(p,&before[p])) return 6;
 struct timespec t0,t1;clock_gettime(CLOCK_MONOTONIC,&t0);
 int64_t largest_port_sequence_gap=0;

 for(int b=0;b<blocks;b++) {
  const uint64_t needed=expected_first+(uint64_t)(b+1)*chunk;
  struct timespec wait_start,wait_now;clock_gettime(CLOCK_MONOTONIC,&wait_start);
  while(lastFrameIdxRx[0]<0 || lastFrameIdxRx[1]<0 ||
        (uint64_t)lastFrameIdxRx[0]*960<needed || (uint64_t)lastFrameIdxRx[1]*960<needed) {
   __sync_synchronize();usleep(5);clock_gettime(CLOCK_MONOTONIC,&wait_now);
   if(wait_now.tv_sec-wait_start.tv_sec+(wait_now.tv_nsec-wait_start.tv_nsec)/1e9>2.0) {
    fprintf(stderr,"CAPTURE_PORT_WAIT_TIMEOUT block=%d needed=%lu port0=%ld port1=%ld\n",b,needed,lastFrameIdxRx[0],lastFrameIdxRx[1]);
    return 9;
   }
  }
  uint8_t *buffers[4]; for(int c=0;c<4;c++) buffers[c]=(uint8_t*)(data[c]+2*b*chunk);
  if(trx_dpdkrf_read(buffers,chunk,&ts,4)!=chunk) return 3;
  if(!b) first=ts;
  if(ts!=first+(uint64_t)b*chunk) discontinuities++;
  int64_t gap=llabs(lastFrameIdxRx[0]-lastFrameIdxRx[1]);
  if(gap>largest_port_sequence_gap) largest_port_sequence_gap=gap;
 }
 printf("CAPTURE timestamp=%lu samples=%d channels=4 discontinuities=%d\n",first,chunk*blocks,discontinuities);
 clock_gettime(CLOCK_MONOTONIC,&t1);
 double seconds=t1.tv_sec-t0.tv_sec+(t1.tv_nsec-t0.tv_nsec)/1e9;
 printf("PORT_SEQUENCE max_gap_packets=%ld end0=%ld end1=%ld\n",largest_port_sequence_gap,lastFrameIdxRx[0],lastFrameIdxRx[1]);
 for(int p=0;p<2;p++) {
  if(rte_eth_stats_get(p,&after[p])) return 7;
  printf("CAPTURE_PORT_STATS port=%d seconds=%.9f rx_packets=%lu tx_packets=%lu rx_bytes=%lu tx_bytes=%lu missed=%lu ierrors=%lu oerrors=%lu no_mbuf=%lu\n",p,seconds,
    after[p].ipackets-before[p].ipackets,after[p].opackets-before[p].opackets,
    after[p].ibytes-before[p].ibytes,after[p].obytes-before[p].obytes,
    after[p].imissed-before[p].imissed,after[p].ierrors-before[p].ierrors,
    after[p].oerrors-before[p].oerrors,after[p].rx_nombuf-before[p].rx_nombuf);
 }
 for(int c=0;c<4;c++) {
  char name[32];snprintf(name,sizeof name,"rx-channel-%d.iq16",c);
  FILE *f=fopen(name,"wbx");if(!f) return 4;
  if(fwrite(data[c],4,chunk*blocks,f)!=(size_t)(chunk*blocks)) return 5;
  fclose(f);
  for(int b=0;b<blocks;b+=4) {
   double power=0;int peak=0;
   for(int j=2*b*chunk;j<2*(b+4)*chunk;j++) { int v=data[c][j];power+=(double)v*v;if(abs(v)>peak) peak=abs(v); }
   printf("IQ_BLOCK channel=%d ms=%d rms=%.3f peak=%d\n",c,b/4,sqrt(power/(8*chunk)),peak);
  }
  free(data[c]);
 }
 return 0;
}
