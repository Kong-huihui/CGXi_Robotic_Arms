/* Read existing calibration values with the vendor getters. Never writes them. */
#include <rte_eal.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>
extern void dpdk_device_start(int,int,int,int,int,int,int);
extern void trx_dpdkrf_getInfo(int);
extern int ctrl_getCaliCoef(int,int32_t*);
extern int ctrl_getCaliTiming(int,int32_t*);
int main(int argc,char **argv) {
 setvbuf(stdout,NULL,_IONBF,0);
 if(rte_eal_init(argc,argv)<0) return 1;
 dpdk_device_start(4,6,5000,1,1,1,0);
 sleep(2);trx_dpdkrf_getInfo(0);sleep(2);
 for(int tx=0;tx<2;tx++) {
  int32_t coef[8],timing[8];ctrl_getCaliCoef(tx,coef);ctrl_getCaliTiming(tx,timing);
  printf("CALIBRATION_READ tx=%d coef=",tx);
  for(int i=0;i<8;i++) printf("%s%d",i?",":"",coef[i]);
  printf(" timing=");for(int i=0;i<8;i++) printf("%s%d",i?",":"",timing[i]);puts("");
 }
 return 0;
}
