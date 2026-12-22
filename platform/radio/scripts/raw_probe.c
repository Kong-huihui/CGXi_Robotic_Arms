
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <errno.h>
#include <sys/socket.h>
#include <net/if.h>
#include <linux/if_packet.h>
#include <linux/if_ether.h>
#include <linux/filter.h>
#include <arpa/inet.h>
#include <poll.h>
typedef struct
{
    uint32_t header;
    uint32_t cmd;
    int32_t reqId;
    uint32_t writeEnable;

    int32_t hwVersion;   // 这几个值靠前放，不要动位置，便于上位机获取硬件信息，并根据硬件做不同选择；
    int32_t boardId;     // 只读；
    int32_t FpgaVersion; // 只读，固件版本
    int32_t ethType;     // 只读，当前通讯方式：1111 - eth; 2222-fiber

    int32_t rebootHw;    // rebootHw = 0x69542918, will reboot hardware;
    int32_t saveDefault; // 51 将当前参数存储到硬件，作为默认参数；注意不要老是调用此函数，FLASH有写次数限制。
    int32_t ipAddr;      // 高 8bit = 51, 低16bit为IP地16位, 剩余byte为port offset。
    int32_t deviceSleep; // 高 8bit = 51, 低16bit作为新值。经过deviceSleep秒后，设备休眠。

    int32_t clockMode;      // 只读，31-高精度； 51-大范围；
    int32_t dataRate;       // 58-8x;54-4x;52-2x; 51 -1x;
    int32_t rfCaliMode;     // 51 auto, 31 always off, 91 -always on; 默认auto模式，即频率变化超过200M校准，否则不校准；
    int32_t oscAutoAdjMode; // 高 8bit = 51, 低16bit有效；3581-gps；3582-trig IN； 3583-auto（GPS和trig，哪个有信号用哪个）； other-无自动校准；

    int32_t trigInMode; // 高 8bit = 51, 0-no trig,free run;  1-trig in; 2-gps;
    int32_t oscOffset;  // 高 8bit = 51-将低16bit作为新值；
    int32_t pad2[2];

    uint32_t fpgaDna[5]; // 板卡dna，只读；
    int32_t temp[3];     // 硬件温度：zynq， 9371-A，9371-B；

    int32_t txAtt_dB[8];  // 高 8bit = 51-将低16bit作为新值；
    int32_t rxGain_dB[8]; // 高 8bit = 51-将低16bit作为新值；

    int32_t caliCoefRx[8];
    int32_t caliCoefTx[8];

    int32_t caliCoefModifiedTx;
    int32_t caliCoefModifiedRx;
    int32_t freqModifiedTx;
    int32_t freqModifiedRx;

    int64_t txFreq; // unit is Hz; 大于1e6有效。工作频点，修改频率立即生效。
    int64_t rxFreq; // unit is Hz; 大于1e6有效。

    uint64_t gpsCnt[4];  // 晶振每秒钟周期数；
    uint64_t trigCnt[4]; // 晶振每秒钟周期数；

    int32_t trigOutPara[4];  // en, period, width; offset;
    int32_t trigOutPara2[4]; // en, period, width; offset;

    int32_t caliTimingRx[8];
    int32_t caliTimingTx[8];
    int32_t caliTimingModifiedTx;
    int32_t caliTimingModifiedRx;

    int32_t gpsValidFlag;
    uint32_t gpsTime;
    int32_t gpsPosLati;
    int32_t gpsPosLongi;
    int32_t pad3[10];

    int32_t uartLenWrite;
    int32_t uartLenRead;
    uint8_t uartData[4 * 26]; //

    int32_t pad4[128 + 3];
    uint32_t tail;
} PC_MSG_SET_HW;
int main(void) {
  int fd=socket(AF_PACKET,SOCK_RAW,htons(ETH_P_ALL));
  if(fd<0) {perror("socket");return 1;}
  int idx=if_nametoindex("enp5s0f0np0");
  struct sockaddr_ll addr={.sll_family=AF_PACKET,.sll_protocol=htons(ETH_P_ALL),.sll_ifindex=idx};
  if(!idx || bind(fd,(struct sockaddr*)&addr,sizeof(addr))) {perror("bind");return 2;}
  struct packet_mreq mr={.mr_ifindex=idx,.mr_type=PACKET_MR_PROMISC};
  if(setsockopt(fd,SOL_PACKET,PACKET_ADD_MEMBERSHIP,&mr,sizeof(mr))) {perror("promisc");return 3;}
  struct sock_filter ins[]={BPF_STMT(BPF_LD|BPF_W|BPF_ABS,56),BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,0x22222222,0,1),BPF_STMT(BPF_RET|BPF_K,9000),BPF_STMT(BPF_RET|BPF_K,0)};
  struct sock_fprog filter={.len=4,.filter=ins};
  if(setsockopt(fd,SOL_SOCKET,SO_ATTACH_FILTER,&filter,sizeof(filter))) {perror("filter");return 4;}
  uint64_t hdr[8]={0x1100ffeeddccbbaa,0x2000450008554422,0x971140004000001c,0xc06601a8c00a0110,0x108202e16d204,0,0x00000102,0xaaaaaaaa22222222};
  unsigned char packet[8256]={0}; memcpy(packet,hdr,64);
  PC_MSG_SET_HW *msg=(void*)(packet+64);
  printf("RAW_PROBE struct=%zu interface=enp5s0f0np0\n",sizeof(*msg));fflush(stdout);
  for(int stage=0;stage<3;stage++) {
    memset(msg,0,sizeof(*msg));
    msg->header=0x12345678;msg->cmd=0x56781111;msg->reqId=600000+stage;msg->writeEnable=1251;msg->ethType=2222;msg->tail=0xa5a5a5a5;
    if(stage==1) {msg->txFreq=3349380000LL;msg->rxFreq=3349380000LL;}
    int ok=0;
    for(int attempt=0;attempt<5 && !ok;attempt++) {
      if(send(fd,packet,sizeof(packet),0)!=sizeof(packet)) {perror("send");return 5;}
      for(int round=0;round<8;round++) {
        struct pollfd pollfd={.fd=fd,.events=POLLIN};
        if(poll(&pollfd,1,100)<=0) continue;
        unsigned char buffer[9000];struct sockaddr_ll from;socklen_t len=sizeof(from);
        int n=recvfrom(fd,buffer,sizeof(buffer),0,(void*)&from,&len);
        if(n<64+(int)sizeof(*msg) || from.sll_pkttype==PACKET_OUTGOING) continue;
        PC_MSG_SET_HW *ack=(void*)(buffer+64);
        printf("RAW_ACK stage=%d req=%d expected=%d header=%x tail=%x txfreq=%ld rxfreq=%ld txatt=%d rxgain=%d\n",stage,ack->reqId,msg->reqId,ack->header,ack->tail,ack->txFreq,ack->rxFreq,ack->txAtt_dB[0],ack->rxGain_dB[0]);fflush(stdout);
        if(ack->reqId==msg->reqId && ack->header==msg->header && ack->tail==msg->tail) {ok=1;break;}
      }
    }
    if(!ok) {printf("RAW_TIMEOUT stage=%d\n",stage);break;}
  }
  close(fd);return 0;
}
