
#include <stdint.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <stdio.h>
#include <string.h>
#include "dpdkrf_lib.h"
#include <math.h>
#include <sys/time.h>
#include <time.h>

int onCmdSetHw(void *setMsg, void *recvMsg);
void FPGADataSetTx(int ant, int startP, int len, int32_t *buf);
void fpgaDataGetRx(int ant, int startP, int len, int32_t *buf);
uint32_t fpgaDataSum32(int type, int ant, int startP, int len);
void fpgaDmaStartTx(int mode, int txPrd);
void fpgaDmaStartRx(int validPointNum, int frameInterval, int frameNum);

#define ETH_PACK_DATA_NUM 320

#define CTRL_MSG_ID_SET_TRX 0x12341111
#define CTRL_MSG_ID_SET_REQ 0x12342222

#define CTRL_MSG_ID_DATA 0x12343333
#define CTRL_MSG_ID_DATA_CHECK 0x12344444
#define CTRL_MSG_ID_REPLY 0x12348888

#define CTRL_MSG_ID_SET_HW 0x56781111
#define CTRL_MSG_HEADER 0x12345678
#define CTRL_MSG_TAIL 0xA5A5A5A5

#define CTRL_MSG_VALID_FLAG 1251

typedef struct
{
    uint32_t header;
    uint32_t cmd;
    int32_t reqId;
    int32_t pad1;

    int32_t txFlag;
    int32_t txPrd;
    int32_t txMode;
    int32_t pad2;

    int32_t rxFlag;
    int32_t rxValidPerPrd;
    int32_t rxInterval;
    int32_t rxPrdNum;

    int32_t rdFlag;
    int32_t rdAntIdx;
    int32_t rdPointStart;
    int32_t rdPointNum;

    int32_t pad_timingAdj[9];
    int32_t pad3[3];

    int32_t pad4[70];
    uint32_t tail;
} PC_MSG_DATA_REQ;

typedef struct
{
    uint32_t header;
    uint32_t cmd;
    int32_t reqId;
    int32_t ant;
    int32_t pointIdx;
    int32_t pointNum;
    int32_t replyData;
    int32_t pad;
    int32_t data[ETH_PACK_DATA_NUM];
    int32_t tail;
} PC_MSG_DATA;

static int32_t gSockSendBuf[8192];
static void eth_packetSend(void *msg, int len);
static void ethSendData(int reqId, int antIdx, int start, int num)
{
    PC_MSG_DATA *pp = (PC_MSG_DATA *)gSockSendBuf;

    memset(pp, 0, sizeof(PC_MSG_DATA));
    pp->header = CTRL_MSG_HEADER;
    pp->tail = CTRL_MSG_TAIL;
    pp->cmd = CTRL_MSG_ID_DATA;
    pp->ant = antIdx;
    pp->reqId = reqId;

    // int32_t *pData = &gDmaBufRx[antIdx][start];

    int ss = 0;
    while (ss < num)
    {
        int t = num - ss;
        if (t > ETH_PACK_DATA_NUM)
        {
            t = ETH_PACK_DATA_NUM;
        }
        pp->pointIdx = start + ss;
        pp->pointNum = t;
        // memcpy(pp->data, pData + ss, t * 4);
        fpgaDataGetRx(antIdx, start + ss, t, pp->data);
        eth_packetSend(pp, sizeof(PC_MSG_DATA));

        ss += t;
    }
    // printf("eth pack send,idx=%d,len=%d !!!\r\n", idx, pp->sampleNum);
}

static void ethSendMsg(int32_t reqId, uint32_t dataCheckSum)
{
    PC_MSG_DATA *pp = (PC_MSG_DATA *)gSockSendBuf;

    memset(pp, 0, sizeof(PC_MSG_DATA));
    pp->header = CTRL_MSG_HEADER;
    pp->cmd = CTRL_MSG_ID_REPLY;
    pp->reqId = reqId;
    pp->replyData = dataCheckSum;
    eth_packetSend(pp, sizeof(PC_MSG_DATA));
}

int msgRevCmdexe(void *revBuf, int revByte)
{
    PC_MSG_DATA *pD = (PC_MSG_DATA *)revBuf;
    PC_MSG_DATA_REQ *pR = (PC_MSG_DATA_REQ *)revBuf;

    if ((revByte > 8) && (pD->header == CTRL_MSG_HEADER))
    {
        if (pD->cmd == CTRL_MSG_ID_DATA)
        {
            FPGADataSetTx(pD->ant, pD->pointIdx, pD->pointNum, pD->data);
            // printf("get cmd: 'tx_data', len=%d, reqId=%d; ant=%d, start=%d, sample=%d; \r\n", revByte, pD->reqId, pD->ant, pD->pointIdx, pD->pointNum);
        }
        else if (pD->cmd == CTRL_MSG_ID_DATA_CHECK)
        {
            uint32_t sum = fpgaDataSum32(1, pD->ant, pD->pointIdx, pD->pointNum);
            ethSendMsg(pD->reqId, sum);
            // printf("get cmd: 'tx_data_check', reqId=%d; idx=%d,%d; checksum=%x\r\n",pD->reqId, pD->pointIdx, pD->pointNum, sum);
        }
        else if (pR->cmd == CTRL_MSG_ID_SET_TRX)
        {
            if (pR->txFlag == CTRL_MSG_VALID_FLAG)
            {
                fpgaDmaStartTx(pR->txMode, pR->txPrd);
            }

            if (pR->rxFlag == CTRL_MSG_VALID_FLAG)
            {
                fpgaDmaStartRx(pR->rxValidPerPrd, pR->rxInterval, pR->rxPrdNum);
            }
            ethSendMsg(pR->reqId, CTRL_MSG_VALID_FLAG);
            // printf("get cmd: 'SET_TRX', reqId=%d; idx=%d,%d;\r\n",pR->reqId, pR->txFlag, pR->rxFlag);
        }
        else if (pR->cmd == CTRL_MSG_ID_SET_REQ)
        {
            if (pR->rdFlag == CTRL_MSG_VALID_FLAG)
            {
                ethSendData(pR->reqId, pR->rdAntIdx, pR->rdPointStart, pR->rdPointNum);
                uint32_t sum = fpgaDataSum32(0, pR->rdAntIdx, pR->rdPointStart, pR->rdPointNum);
                ethSendMsg(pR->reqId, sum);
            }

            // printf("get eth cmd: %d, reqID=%d; ant=%d,rdPointStart=%d;rdPointNum=%d; \r\n",
            //       revByte, pR->reqId, pR->rdAntIdx, pR->rdPointStart, pR->rdPointNum);
        }
        else if (pD->cmd == CTRL_MSG_ID_SET_HW)
        {
            // FPGASetTxMode(1, -1, -1);
            onCmdSetHw(pD, gSockSendBuf);
            eth_packetSend(gSockSendBuf, revByte);
            // printf("get eth cmd: PC_MSG_SET_HW %d\r\n", revByte);
        }
        else
        {
            printf("error!! header ok, unknown cmd; revByte=%d,cmd=%x !!!\r\n", revByte, pD->cmd);
        }
    }
    else
    {
        printf("error cmd revByte=%d!!!\r\n", revByte);
    }

    return 0;
}

/////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
uint32_t sum32(void *buf, int n)
{
    uint32_t *p32 = buf;
    uint32_t sum = 0;
    for (int i = 0; i < n; i++)
        sum += p32[i];
    return sum;
}

static int socketInitFlag = 0;
static int sock;
static struct sockaddr_in remote;

static void eth_packetSend(void *data, int ll)
{
    if (socketInitFlag == 0)
        return;

    int n = ll / 4;
    uint32_t sum = sum32(data, n);
    *(((uint32_t *)data) + n) = 0 - sum;
    int len = ll + 4;

    sendto(sock, (char *)data, len, 0, (struct sockaddr *)&remote, sizeof(remote));
}

#define SOCKET_MAX_RX_BUF_SIZE 4096
static char gSocketBufRecv[SOCKET_MAX_RX_BUF_SIZE];
int tskGuiSock(void *p)
{
    struct sockaddr_in sin;
    memset(&sin, 0, sizeof(sin));
    sin.sin_family = AF_INET;

    memset(&remote, 0, sizeof(remote));
    remote.sin_family = AF_INET;
    remote.sin_port = htons(9527);

    sin.sin_port = htons(9528);
#if PLAT_FORM_WIN
    sin.sin_addr.S_un.S_addr = inet_addr(UI_IP_RECV);
    // remote.sin_addr.S_un.S_addr = inet_addr(UI_IP_SEND);
#else
    sin.sin_addr.s_addr = htonl(INADDR_ANY);
    // remote.sin_addr.s_addr = inet_addr("192.168.199.11");
#endif

    sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);

    int iRet = bind(sock, (struct sockaddr *)&sin, sizeof(sin));
    if (iRet < 0)
    {
        printf("GUI bind error !");
        return 0;
    }

    while (1)
    {
        struct sockaddr_in addrTmp;
        socklen_t pc_len = sizeof(struct sockaddr);
        int revByte = recvfrom(sock, gSocketBufRecv, SOCKET_MAX_RX_BUF_SIZE, 0, (struct sockaddr *)&addrTmp, &pc_len);
        if ((revByte > 30) && (0 == sum32(gSocketBufRecv, revByte / 4)))
        {
            remote.sin_addr.s_addr = addrTmp.sin_addr.s_addr;
            socketInitFlag = 1;

            msgRevCmdexe(gSocketBufRecv, revByte);
        }
    }
}
///////////////////////////////////////////////////////////////////////////////////////////////////
static int gPackageNum = 600;
static int gSlotNum = 20;
extern int32_t *gDataBuffPtr_tx[8];
extern int32_t *gDataBuffPtr_rx[8];

static int32_t gDmaBufRx[8][1024 * 1024 * 8] __attribute__((aligned(8)));

void FPGADataSetTx(int ant, int startP, int len, int32_t *buf)
{
    if (startP + len > SAMPLE_PER_PACKAGE * gPackageNum)
        len = SAMPLE_PER_PACKAGE * gPackageNum - startP;

    memcpy(&gDataBuffPtr_tx[ant][startP], buf, len * 4);

    return;
}

void fpgaDataGetRx(int ant, int startP, int len, int32_t *buf)
{
    if (startP + len > SAMPLE_PER_PACKAGE * gPackageNum)
        len = SAMPLE_PER_PACKAGE * gPackageNum - startP;

    memcpy(buf, &gDmaBufRx[ant][startP], len * 4);
    return;
}

uint32_t fpgaDataSum32(int type, int ant, int startP, int len)
{
    uint32_t sum = 0;
    if (type)
    {
        for (int i = 0; i < len; i++)
            sum += gDataBuffPtr_tx[ant][startP + i];
    }
    else
    {
        for (int i = 0; i < len; i++)
            sum += gDmaBufRx[ant][startP + i];
    }

    return sum;
}

void fpgaDmaStartTx(int mode, int txPrd)
{
    // set tx data period
    int len = SAMPLE_PER_PACKAGE * gPackageNum;
    for (int pos = txPrd; pos + txPrd < len; pos += txPrd)
    {
        for (int ant = 0; ant < 8; ant++)
            memcpy(&gDataBuffPtr_tx[ant][pos], &gDataBuffPtr_tx[ant][0], txPrd * 4);
    }
    return;
}

void fpgaDmaStartRx(int validPointNum, int frameInterval, int frameNum)
{
    static int32_t tmpBuf[8][SAMPLE_PER_PACKAGE * 800];
    while (1)
    {
        uint64_t ts = usr_get_slot_number();
        if ((ts % gSlotNum) == (gSlotNum - 1))
        {
            for (int ss = 0; ss < 4; ss++) // 分4次，避免读写冲突；
            {
                for (int ant = 0; ant < 8; ant++)
                    memcpy(&tmpBuf[ant][ss * SAMPLE_PER_PACKAGE * gPackageNum / 4], &gDataBuffPtr_rx[ant][ss * SAMPLE_PER_PACKAGE * gPackageNum / 4], SAMPLE_PER_PACKAGE * gPackageNum);
            }
            break;
        }
    }

    // 简单处理，
    (void)frameInterval;
    for (int ant = 0; ant < 8; ant++)
        memcpy(&gDmaBufRx[ant][0], &tmpBuf[ant][0], validPointNum * frameNum * 4);

    return;
}