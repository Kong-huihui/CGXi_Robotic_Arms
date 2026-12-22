#include <rte_eal.h>
#include <rte_ethdev.h>
#include <stdio.h>
#include <unistd.h>
#include <time.h>
extern void dpdk_device_start(int,int,int,int,int,int,int);
static double now(void) {struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec/1e9;}
int main(int argc,char **argv) {
 setvbuf(stdout,NULL,_IONBF,0);
 if(rte_eal_init(argc,argv)<0) return 1;
 dpdk_device_start(4,12,5000,1,1,1,0);
 sleep(5);
 struct rte_eth_stats first[2],last[2];
 for(int p=0;p<2;p++) if(rte_eth_stats_get(p,&first[p])) return 2;
 double start=now();sleep(10);double seconds=now()-start;
 for(int p=0;p<2;p++) {
  if(rte_eth_stats_get(p,&last[p])) return 3;
  printf("PCIE_TRAFFIC port=%d seconds=%.6f rx_packets=%lu tx_packets=%lu rx_bytes=%lu tx_bytes=%lu missed=%lu errors=%lu no_mbuf=%lu\n",
    p,seconds,last[p].ipackets-first[p].ipackets,last[p].opackets-first[p].opackets,
    last[p].ibytes-first[p].ibytes,last[p].obytes-first[p].obytes,
    last[p].imissed-first[p].imissed,last[p].ierrors-first[p].ierrors,last[p].rx_nombuf-first[p].rx_nombuf);
 }
 return 0;
}
