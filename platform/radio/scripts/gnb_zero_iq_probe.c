#include <rte_eal.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>
extern void dpdk_device_start(int,int,int,int,int,int,int);
extern void trx_dpdkrf_getInfo(int);
extern void trx_dpdkrf_gainTx(int*,int);
extern void trx_dpdkrf_gainRx(int*,int);
extern void trx_dpdkrf_setFreq(int64_t,int64_t,int);
int main(int argc,char **argv) {
  setvbuf(stdout,NULL,_IONBF,0);
  if(rte_eal_init(argc,argv)<0) return 1;
  dpdk_device_start(4,6,5000,1,1,1,0);
  sleep(2);
  int gain[8]={0};
  trx_dpdkrf_setFreq(3349380000LL,3349380000LL,0);
  trx_dpdkrf_gainTx(gain,1);
  trx_dpdkrf_gainRx(gain,1);
  trx_dpdkrf_getInfo(0);
  sleep(45);
  puts("PROBE_COMPLETE: no OAI or generated waveform, TX buffers initialized to zero");
  return 0;
}
