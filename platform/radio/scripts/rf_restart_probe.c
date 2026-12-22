#include <rte_eal.h>
#include <stdio.h>
#include <unistd.h>
#include <stdlib.h>
extern void dpdk_device_start(int,int,int,int,int,int,int);
extern int migration_request_rf_restart(void);
int main(int argc,char **argv) {
 setvbuf(stdout,NULL,_IONBF,0);
 /* Keep the vendor zero-IQ heartbeat while obtaining the guarded identity. */
 unsetenv("DPDKRF_CONTROL_ONLY");
 if(rte_eal_init(argc,argv)<0) return 1;
 dpdk_device_start(4,6,5000,1,1,1,0);
 int result=-1;
 for(int i=0;i<20 && result==-1;i++) {usleep(250000);result=migration_request_rf_restart();}
 printf("RF_RESTART_REQUEST result=%d (0=queued once; -1=control pending; -2=unexpected board)\n",result);
 if(result==0) sleep(3);
 return result==0?0:1;
}
