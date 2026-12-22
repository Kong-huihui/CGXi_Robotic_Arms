from pathlib import Path
r=Path(__file__).resolve().parents[1]
s=(r/'driver-source/drv_if.c').read_text()
struct=s[s.index('typedef struct'):s.index('} PC_MSG_SET_HW;')+len('} PC_MSG_SET_HW;')]
code=r'''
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
STRUCT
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
'''.replace('STRUCT',struct)
(r/'scripts/raw_probe.c').write_text(code)
