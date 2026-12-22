
#include <stdint.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h> /** For SLEEP **/
#include <sys/time.h>

#include <netinet/ip.h>
#include <linux/tcp.h>

#include <sys/types.h>
#include <fcntl.h>
#include <errno.h>

#include <sys/ioctl.h>

#include "dpdkrf_lib.h"

#define UI_MSG_HEADER 0x12345678
#define UI_MSG_TAIL 0x5555aaaa

#define UI_MSG_ANT_1 0x1110
#define UI_MSG_ANT_2 0x1111
#define UI_MSG_ANT_3 0x1112
#define UI_MSG_ANT_4 0x1113
#define UI_MSG_LOG 0x5555

#define UI_MAX_PACK_SIZE 32768
#define MAX_CLIENTS 100

//#define TCP_ENA
typedef struct
{
    uint32_t header; //
    uint32_t cmd;
    uint32_t dataLen;
    uint32_t idx;
    uint32_t mode;
    uint32_t tail;
} STRUCT_UI_MSG_HEAD;

///////////////////////////////////////////////////////////////////////////////////
int gWorkMode = 0;

int socketInitFlag = 0;
int client_socket;
uint8_t gGuiRecvBuf[UI_MAX_PACK_SIZE];
uint8_t gPlotBuf[UI_MAX_PACK_SIZE];
struct sockaddr_in client_address;

int32_t sock_send_buf[1030*4*256] = {0};
int sock_send_len = 0;
int sock_buf_num = 0;
int sock_w_id = 0;
int sock_s_id = 0;

int32_t dump_data_buf[512*4*100] = {0};
extern int dumpperiod;
extern int dumptimes;
uint32_t cal_amp(int16_t *dataIn, int len)
{
    int i;
    uint32_t sumA = 0;
    for(i=0;i<len;i++)
    {
        sumA += abs(dataIn[i]);
    }
    sumA = sumA/len;
    return sumA;
}

void set_nonblocking(int sockfd) {
    int flags = fcntl(sockfd, F_GETFL, 0);
    if (flags == -1) {
        perror("fcntl F_GETFL");
        close(sockfd);
        exit(1);
    }
    int ret;
    ret = fcntl(sockfd, F_SETFL, flags | O_NONBLOCK);
    if ( ret == -1) {
        perror("fcntl F_SETFL");
        close(sockfd);
        exit(1);
    }
    flags = fcntl(sockfd, F_GETFL, 0);
    printf("flags %d, ret %d\n", flags, ret);
}

#ifdef TCP_ENA
int tskGuiSock(void *p)
{
    
    int server_socket;
    struct sockaddr_in server_address;
    socklen_t client_address_length;
     int client_count = 0;

    // 创建服务器套接字
    server_socket = socket(AF_INET, SOCK_STREAM, 0);
    if (server_socket == -1) {
        perror("创建套接字出错");
        return 1;
    }

    int reuse = 1;
    if (setsockopt(server_socket, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse)) < 0) {
        perror("setsockopt failed");
        return 1;
    }

    // 配置服务器地址结构体
    server_address.sin_family = AF_INET;
    server_address.sin_addr.s_addr = INADDR_ANY;
    server_address.sin_port = htons(8888);

    // 绑定服务器套接字到指定地址和端口
    if (bind(server_socket, (struct sockaddr *)&server_address, sizeof(server_address)) == -1) {
        perror("绑定套接字出错");
        close(server_socket);
        return 1;
    }

    // 监听客户端连接请求
    if (listen(server_socket, MAX_CLIENTS) == -1) {
        perror("监听套接字出错");
        close(server_socket);
        return 1;
    }

    printf("服务器正在监听端口 %d...\n", 8888); 
    
    while (1)    
   {
        client_address_length = sizeof(client_address);
        // 接受客户端连接
        client_socket = accept(server_socket, (struct sockaddr *)&client_address, &client_address_length);
        if (client_socket == -1) {
            perror("accept error\n");
            continue;
        }

        char client_ip[INET_ADDRSTRLEN];
        inet_ntop(AF_INET, &(client_address.sin_addr), client_ip, INET_ADDRSTRLEN);
        int client_port = ntohs(client_address.sin_port);
          
        
        printf("connected ip %s, port %d\n", client_ip, client_port);
        
        #if 0
        int n = recv(client_socket, gGuiRecvBuf, UI_MAX_PACK_SIZE, 0); 

        //int n = read(client_socket, gGuiRecvBuf, UI_MAX_PACK_SIZE); 
         gGuiRecvBuf[n] = '\0';
        printf("从客户端 %s:%d 收到消息: %s", client_ip, client_port, gGuiRecvBuf);
        // int ff = write(client_socket, (char *)gGuiRecvBuf, n);
        //        struct tcp_info info; 
		//int len1=sizeof(info); 
		//getsockopt(client_socket, IPPROTO_TCP, TCP_INFO, &info, (socklen_t *)&len1); 
		//printf("000 info.tcpi_state %d\n",info.tcpi_state ); 
        // int ff =  send(client_socket, (char *)gGuiRecvBuf, n, 0);

       struct tcp_info info; 
		int len1=sizeof(info); 
		while (1)
        {
            int nn = 0;
            while(nn < 10)
            {
                for (int i=0;i<100;i++)
                gGuiRecvBuf[i] = i;
                int ret = getsockopt(client_socket, IPPROTO_TCP, TCP_INFO, &info, (socklen_t *)&len1); 
                printf("000 info.tcpi_state %d\n",info.tcpi_state ); 
                if((info.tcpi_state==1)) 
                {
                    int ff =  send(client_socket, (char *)gGuiRecvBuf, 100, 0);
                    printf("ff %d, nn %d, ret %d\n", ff, nn,ret);
                }
                usleep(1000);
                nn++;
            }         
            socketInitFlag = 1;
            while(socketInitFlag == 1)
               usleep(1000);
        }
        #endif
        
        //set_nonblocking(client_socket);
        // 设置新接入的socket为非阻塞模式
        #if 0
        int opt = 1;
        int ret = ioctl(client_socket, FIONBIO, (unsigned long*)&opt);
        printf("ret %d\n", ret);
        if (ret != 0) {
                        perror("ioctl");
                        exit(EXIT_FAILURE);
        }
        #endif
        socketInitFlag = 1;
        int cnt = 0;
        while (1)
        {
            
            usleep(10);

            //int n = read(client_socket, gGuiRecvBuf, UI_MAX_PACK_SIZE); 
 #if 0
            int n = recv(client_socket, gGuiRecvBuf, UI_MAX_PACK_SIZE, 0); 
            if (n > 0)
            {              
                STRUCT_UI_PARA *p = (STRUCT_UI_PARA *)gGuiRecvBuf;
                if ((p->header == UI_MSG_HEADER) && (p->tail == UI_MSG_TAIL))
                {
                    memcpy(&gUiLogPara, p, sizeof(STRUCT_UI_PARA));

                    int maxDataLen = UI_MAX_PACK_SIZE / 4;
                    if (gUiLogPara.showAntIdx == 5)
                        maxDataLen /= 4;
                    if (gUiLogPara.showDataLen > maxDataLen)
                        gUiLogPara.showDataLen = maxDataLen;
                    // printf("gui recv:remote=0x%x; n=%d;cnt=%d;hw=%d; showLen=%d;\r\n", remote.sin_addr, p->msgCnt, p->hwModified, gUiLogPara.showDataLen);
                }
            }
            else if (n == 0) {
               printf("client is disconneted %s:%d 已断开连接\n", client_ip, client_port);
               socketInitFlag = 0;
               close(client_socket);
               break;
            } 
            //else if (n < 0) {
            //      perror("read socket error");
            //}
            //printf("here\n");
#endif
#if 1
            if (sock_s_id < sock_w_id)
            {
                int ff =  send(client_socket, (char *)&sock_send_buf[sock_send_len * sock_s_id], sock_send_len*4, 0);
                if (ff < 0)
                {
                    perror("send");
                    printf("GUI send error ! ff %d, sock_s_id %d, cnt %d\n", ff, sock_s_id, cnt);                      
                }
                else
                {
                    //printf("socket send %d, cnt %d, sock_send_len %d\n", sock_s_id, cnt, sock_send_len);
                    sock_s_id++;
                    cnt++;
                    if (sock_s_id == sock_buf_num)
                    {
                        sock_w_id = 0;
                        sock_s_id = 0;
                    }
                }
            }
            #endif
        }
    }

}
#else
int server_socket;

int tskWaitSock(void *p)
{
    struct sockaddr_in sin;
    socklen_t client_address_length;
    memset(&sin, 0, sizeof(sin));
    sin.sin_family = AF_INET;

    memset(&client_address, 0, sizeof(client_address));
     client_address.sin_family = AF_INET;

    sin.sin_port = htons(9528);
    //client_address.sin_port = htons(9528);
#if PLAT_FORM_WIN
    sin.sin_addr.S_un.S_addr = inet_addr(UI_IP_RECV);
    // remote.sin_addr.S_un.S_addr = inet_addr(UI_IP_SEND);
#else
    sin.sin_addr.s_addr = htonl(INADDR_ANY);
    // remote.sin_addr.s_addr = inet_addr("192.168.199.11");
#endif

    server_socket = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);

    int iRet = bind(server_socket, (struct sockaddr *)&sin, sizeof(sin));
    if (iRet < 0)
    {
        printf("GUI bind error !");
        // closesocket(sock);
        return 0;
    }
    // printf("gui task start\r\n");

    int len = sizeof(struct sockaddr);
    struct sockaddr_in addr_tmp;
    while (1)
    {
        int n = recvfrom(server_socket, gGuiRecvBuf, UI_MAX_PACK_SIZE, 0, (struct sockaddr *)&addr_tmp, &len);
        if (n > 0)
        {
            client_address.sin_addr.s_addr = addr_tmp.sin_addr.s_addr;
            client_address.sin_port = addr_tmp.sin_port;
            char client_ip[INET_ADDRSTRLEN];
            inet_ntop(AF_INET, &(client_address.sin_addr), client_ip, INET_ADDRSTRLEN);
            int client_port = ntohs(client_address.sin_port);
            printf("connected, add %s, port %d\n", client_ip, client_port);
            socketInitFlag = 1;
        }
    }
}
extern int g_out_flag;
int tskGuiSock(void *p)
{
   socklen_t client_address_length;
   int cnt = 0;
   static int flag_old = 0;
    while (1)
    {
        usleep(10);
        if (sock_s_id < sock_w_id)
        {
            int ff = sendto(server_socket, (char *)&sock_send_buf[sock_send_len * sock_s_id], sock_send_len*4, 0, (struct sockaddr *)&client_address, sizeof(client_address));
            if (ff < 0)
            {
                perror("send");
                printf("GUI send error ! ff %d, sock_s_id %d, cnt %d\n", ff, sock_s_id, cnt);                      
            }
            else if (ff == 0)
            {
                printf("ff == 0\n"); 
            }
            else
            {
                //printf("socket send %d, cnt %d, sock_send_len %d\n", sock_s_id, cnt, sock_send_len);
                sock_s_id++;
                cnt++;
                if (sock_s_id == sock_buf_num)
                {
                    sock_w_id = 0;
                    sock_s_id = 0;
                }
            }
        }
        if (g_out_flag == -1)
        {
            FILE *input_fd = fopen("output_flag.txt","r");
            if (input_fd==NULL){
                    printf("Error opening0 \n");				       
            }
            else
            {
                char c = fgetc(input_fd);
                int c_int = c - '0';
                if ((c_int > 0) && (c_int != flag_old))
                {
                    g_out_flag = 0;
                    printf("begin to logging...flag_old %d, new %d\n", flag_old, c_int);
                    flag_old = c_int;
                    //printf("begin to logging...flag_old %d\n", flag_old);
                }
                fclose(input_fd);
            }
        }
        else if (g_out_flag == 1)
        {
            char filename[1024];
            static int fid = 0;	
	        FILE *output_fd = NULL;
	     		sprintf(filename,"csi_data_4ant_freq_%d.am",fid);
                output_fd = fopen(filename,"w+");
				if (output_fd==NULL){
				printf("Error opening1 \n");
				}

				if (output_fd) {
					printf("output csi data %d\n", fid);
					fwrite(dump_data_buf,sizeof(int32_t),512*4*dumptimes,output_fd);
				fclose(output_fd);
			    }
                fid++;
            g_out_flag = -1;
        }
    }
}

#if 0
int tskGuiSock(void *p)
{
    int server_socket;
    struct sockaddr_in sin;
    socklen_t client_address_length;
    memset(&sin, 0, sizeof(sin));
    sin.sin_family = AF_INET;

    memset(&client_address, 0, sizeof(client_address));
     client_address.sin_family = AF_INET;

    sin.sin_port = htons(9528);
    //client_address.sin_port = htons(9528);
#if PLAT_FORM_WIN
    sin.sin_addr.S_un.S_addr = inet_addr(UI_IP_RECV);
    // remote.sin_addr.S_un.S_addr = inet_addr(UI_IP_SEND);
#else
    sin.sin_addr.s_addr = htonl(INADDR_ANY);
    // remote.sin_addr.s_addr = inet_addr("192.168.199.11");
#endif

    server_socket = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);

    int iRet = bind(server_socket, (struct sockaddr *)&sin, sizeof(sin));
    if (iRet < 0)
    {
        printf("GUI bind error !");
        // closesocket(sock);
        return 0;
    }
    // printf("gui task start\r\n");

    int len = sizeof(struct sockaddr);
    struct sockaddr_in addr_tmp;
    int n = recvfrom(server_socket, gGuiRecvBuf, UI_MAX_PACK_SIZE, 0, (struct sockaddr *)&addr_tmp, &len);
    if (n > 0)
    {
        client_address.sin_addr.s_addr = addr_tmp.sin_addr.s_addr;
        client_address.sin_port = addr_tmp.sin_port;
        char client_ip[INET_ADDRSTRLEN];
        inet_ntop(AF_INET, &(client_address.sin_addr), client_ip, INET_ADDRSTRLEN);
        int client_port = ntohs(client_address.sin_port);
        printf("connected, add %s, port %d\n", client_ip, client_port);
        socketInitFlag = 1;
    }

    int cnt = 0;
    while (1)
    {
            
        usleep(10);
        if (sock_s_id < sock_w_id)
        {
            int ff = sendto(server_socket, (char *)&sock_send_buf[sock_send_len * sock_s_id], sock_send_len*4, 0, (struct sockaddr *)&client_address, sizeof(client_address));
            if (ff < 0)
            {
                perror("send");
                printf("GUI send error ! ff %d, sock_s_id %d, cnt %d\n", ff, sock_s_id, cnt);                      
            }
            else if (ff == 0)
            {
                printf("ff == 0\n"); 
            }
            else
            {
                //printf("socket send %d, cnt %d, sock_send_len %d\n", sock_s_id, cnt, sock_send_len);
                sock_s_id++;
                cnt++;
                if (sock_s_id == sock_buf_num)
                {
                    sock_w_id = 0;
                    sock_s_id = 0;
                }
            }
        }
    }
}
#endif
#endif

void dataPlot(int tsNum, int antNum, int period, int32_t *ant1, int32_t *ant2, int32_t *ant3, int32_t *ant4)
{
    // 数据buffer长度为一帧，即SAMPLE_PER_PACKAGE * PACKAGE_PER_SLOT * SLOT_PER_FRAME个数据后，循环。
    // 数据采集的周期要与这个长度能凑成整数倍，才能没帧的采集位置不变，否则每帧位置都变，代码会复杂。
    // 能凑成slot的倍数更好，实现起来更简单；

    int ts = tsNum % (SLOT_PER_FRAME*period);
    static int logIdx = 0;
    int dataLen = 1024/2; // 有效数据长度
    int dataStart = 512;
    int prdNum = 256;   // 一次处理多少个prd的数据；
    
    if (socketInitFlag == 0)
       return;

    if (ts  == 0)
    {
         gWorkMode = 1111;        
        int pos = ts * SLOT_SAMPLE_NUM + dataStart;
        if (logIdx == 0)
        {
            sock_send_len = dataLen*antNum + sizeof(STRUCT_UI_MSG_HEAD)/4;
            sock_buf_num = 4;
            printf("sock_send_len %d, sock_buf_num %d, sock_w_id %d, sock_s_id %d\n", sock_send_len, sock_buf_num, sock_w_id, sock_s_id);
        }

        if (sock_w_id < sock_buf_num)
        {
            STRUCT_UI_MSG_HEAD *p = (STRUCT_UI_MSG_HEAD *)&sock_send_buf[sock_send_len*sock_w_id];
            p->header = UI_MSG_HEADER;
            p->tail = UI_MSG_TAIL;
            p->cmd = UI_MSG_ANT_4;
            p->idx = logIdx++;
            p->dataLen = dataLen;
            p->mode = gWorkMode;
            
            if (antNum == 1)
            {
                p->cmd = UI_MSG_ANT_1;
                memcpy(&sock_send_buf[sock_send_len*sock_w_id + sizeof(STRUCT_UI_MSG_HEAD)/4],(ant4 + pos), dataLen * 4);
            }
            else
            {
                p->cmd = UI_MSG_ANT_1;
                memcpy( &sock_send_buf[sock_send_len*sock_w_id + sizeof(STRUCT_UI_MSG_HEAD)/4],(ant1 + pos), dataLen * 4);
                memcpy( &sock_send_buf[sock_send_len*sock_w_id + sizeof(STRUCT_UI_MSG_HEAD)/4 + dataLen],(ant2 + pos), dataLen * 4);
                memcpy( &sock_send_buf[sock_send_len*sock_w_id + sizeof(STRUCT_UI_MSG_HEAD)/4 + dataLen*2],(ant3 + pos), dataLen * 4);
                memcpy( &sock_send_buf[sock_send_len*sock_w_id + sizeof(STRUCT_UI_MSG_HEAD)/4 + dataLen*3],(ant4 + pos), dataLen * 4);
            }
            //if (sock_w_id == 0)
            //   printf("send logIdx %d\n", logIdx-1);
            sock_w_id++;

        }
        else
        {
            logIdx++;
            printf("logidx %d missed\n", logIdx);
        }
        //printf("tsNum %d, logIdx %d, wid %d, sid %d, sock_flag_buf[%d]=%d\n", tsNum, logIdx, sock_w_id, sock_s_id, sock_w_id, sock_flag_buf[sock_w_id] );
    }
    
}

void dataDump(int tsNum, int antNum, int period, int32_t *ant1, int32_t *ant2, int32_t *ant3, int32_t *ant4)
{
    // 数据buffer长度为一帧，即SAMPLE_PER_PACKAGE * PACKAGE_PER_SLOT * SLOT_PER_FRAME个数据后，循环。
    // 数据采集的周期要与这个长度能凑成整数倍，才能没帧的采集位置不变，否则每帧位置都变，代码会复杂。
    // 能凑成slot的倍数更好，实现起来更简单；

    int ts = tsNum % (SLOT_PER_FRAME*dumpperiod);
    static int dumpIdx = 0;
    int dataLen = 512; // 有效数据长度
    int dataStart = 512;

    if (g_out_flag != 0)
        return;
    if (ts  == 0)
    {
         gWorkMode = 1111;        
        int pos = ts * SLOT_SAMPLE_NUM + dataStart;

        if (dumpIdx < dumptimes)
        {
            memcpy( &dump_data_buf[dataLen*(dumpIdx*4)],(ant1 + pos), dataLen * 4);
            memcpy( &dump_data_buf[dataLen*(dumpIdx*4+1)],(ant2 + pos), dataLen * 4);
            memcpy( &dump_data_buf[dataLen*(dumpIdx*4+2)],(ant3 + pos), dataLen * 4);
            memcpy( &dump_data_buf[dataLen*(dumpIdx*4+3)],(ant4 + pos), dataLen * 4);
            dumpIdx++;
            if (dumpIdx >= dumptimes)
            {
                g_out_flag = 1;
                dumpIdx = 0;
            }
            //printf("dumpIdx %d, dumpperiod %d\n", dumpIdx, dumpperiod);
        }
    }
    
}

