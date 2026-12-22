/* Bounded raw receive probe; transmit buffers stay zero, no OAI/UE attach. */
#include <rte_eal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <math.h>
#include <sys/stat.h>
extern void dpdk_device_start(int,int,int,int,int,int,int);
extern void trx_dpdkrf_gainRx(int,int,int,int,int);
extern void trx_dpdkrf_setFreq(int64_t,int64_t,int);
extern int32_t trx_dpdkrf_read(uint8_t **,uint32_t,uint64_t *,int);
int main(int argc,char **argv) {
 setvbuf(stdout,NULL,_IONBF,0);umask(0077);
 if(rte_eal_init(argc,argv)<0) return 1;
 dpdk_device_start(4,12,5000,1,2,1,0);
 sleep(2);trx_dpdkrf_setFreq(3349380000LL,3349380000LL,0);
 trx_dpdkrf_gainRx(30,30,30,30,0);sleep(2);
 const int chunk=30720,blocks=160;
 int16_t *data[2];
 for(int c=0;c<2;c++) if(posix_memalign((void**)&data[c],64,chunk*blocks*4)) return 2;
 uint64_t first=0,ts=0;int discontinuities=0;
 for(int b=0;b<blocks;b++) {
  uint8_t *buffers[2]={(uint8_t*)(data[0]+2*b*chunk),(uint8_t*)(data[1]+2*b*chunk)};
  if(trx_dpdkrf_read(buffers,chunk,&ts,2)!=chunk) return 3;
  if(!b) first=ts;
  if(ts!=first+(uint64_t)b*chunk) discontinuities++;
 }
 printf("CAPTURE timestamp=%lu samples=%d channels=2 discontinuities=%d\n",first,chunk*blocks,discontinuities);
 for(int c=0;c<2;c++) {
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
