

#include <stdio.h>
#include <string.h>
#include <math.h>
#include <unistd.h>
#include <stdint.h>
#include <time.h>

#include "dpdkrf_lib.h"
#include "drv_if.h"

#define CTRL_MSG_ID_SET_HW 0x56781111

#define CTRL_MSG_HEADER 0x12345678
#define CTRL_MSG_TAIL 0xA5A5A5A5

#define CTRL_MSG_VALID_FLAG 1251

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

unsigned dpdk_control_message_size(void) { return sizeof(PC_MSG_SET_HW); }

////////////////////////////////////////////////////////////////////////////////////////////////////////
static PC_MSG_SET_HW gHwSetting;
int ctrl_msgSend(PC_MSG_SET_HW *pp, int delay);
static volatile int gCtrlRecvCnt = 0;

static void *ctrl_msgInit()
{
    static char gSendBuf[2048];
    PC_MSG_SET_HW *pp = (PC_MSG_SET_HW *)gSendBuf;

    static int gCtrlReqCnt = 6;
    gCtrlReqCnt += 10;
    if (gCtrlReqCnt < 0)
        gCtrlReqCnt = 6;

    memset(pp, 0, sizeof(PC_MSG_SET_HW));
    pp->header = CTRL_MSG_HEADER;
    pp->cmd = CTRL_MSG_ID_SET_HW;
    pp->tail = CTRL_MSG_TAIL;
    pp->reqId = gCtrlReqCnt;
    pp->writeEnable = CTRL_MSG_VALID_FLAG;

    return pp;
}

int ctrl_setFreq(int64_t freq_tx, int64_t freq_rx)
{
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    pp->txFreq = freq_tx;
    pp->rxFreq = freq_rx;
    return ctrl_msgSend(pp, 50000);
}

int ctrl_setAttTx(int32_t *att, int mask)
{
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    for (int i = 0; i < 8; i++)
    {
        if ((mask >> i) & 1)
        {
            pp->txAtt_dB[i] = (att[i] & 0xffff) | (51 << 24);
        }
    }
    return ctrl_msgSend(pp, 0);
}

int ctrl_setAttRx(int32_t *att, int mask)
{
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    for (int i = 0; i < 8; i++)
    {
        if ((mask >> i) & 1)
        {
            pp->rxGain_dB[i] = (att[i] & 0xffff) | (51 << 24);
        }
    }
   
    return ctrl_msgSend(pp, 0);
}

int ctrl_setOsc(int oscOffset)
{
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    pp->oscOffset = (oscOffset & 0xffff) | (51 << 24);
    return ctrl_msgSend(pp, 0);
}

int ctrl_setOscAutoMode(int oscAutoAdjMode)
{
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    pp->oscAutoAdjMode = (oscAutoAdjMode & 0xffff) | (51 << 24);
    return ctrl_msgSend(pp, 0);
}

int ctrl_setTrigInMode(int trigInMode)
{
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    pp->trigInMode = (trigInMode & 0xffff) | (51 << 24);
    return ctrl_msgSend(pp, 0);
}

int ctrl_setTrigOut(int period, int pulse, int offset)
{
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    pp->trigOutPara[0] = 51;
    pp->trigOutPara[1] = period;
    pp->trigOutPara[2] = pulse;
    pp->trigOutPara[3] = offset;
    return ctrl_msgSend(pp, 0);
}

int ctrl_setCaliTiming(int trx, int32_t *timing)
{
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    if (trx)
    {
        memcpy(pp->caliTimingTx, timing, sizeof(int32_t) * 8);
        pp->caliTimingModifiedTx = 51;
    }
    else
    {
        memcpy(pp->caliTimingRx, timing, sizeof(int32_t) * 8);
        pp->caliTimingModifiedRx = 51;
    }
    return ctrl_msgSend(pp, 0);
}

int ctrl_setCaliCoef(int trx, int32_t *coef)
{
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    if (trx)
    {
        memcpy(pp->caliCoefTx, coef, sizeof(int32_t) * 8);
        pp->caliCoefModifiedTx = 51;
    }
    else
    {
        memcpy(pp->caliCoefRx, coef, sizeof(int32_t) * 8);
        pp->caliCoefModifiedRx = 51;
    }
    return ctrl_msgSend(pp, 0);
}

int ctrl_saveDefault(int ipAddr)
{
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    pp->saveDefault = 51;

    if ((ipAddr >> 24) == 51)
    {
        pp->ipAddr = ipAddr;
        printf("IP changed: ipAddr=%x, port offset=%d. IP=192.168.%d.%d;\n", ipAddr, (ipAddr >> 16) & 0xff, (ipAddr >> 8) & 0xff, (ipAddr) & 0xff);
    }
    return ctrl_msgSend(pp, 0);
}

/////////////////////////////////////////////////////////////////////////////////////////////
int ctrl_update()
{
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    pp->writeEnable = 0;

    return ctrl_msgSend(pp, 0);
}

int ctrl_getBoardInfo(int32_t *info)
{
    info[0] = gHwSetting.hwVersion;
    info[1] = gHwSetting.boardId;     // 只读；
    info[2] = gHwSetting.FpgaVersion; // 只读，固件版本
    info[3] = gHwSetting.ethType;     // 只读，当前通讯方式：1111 - eth; 2222-fiber
    return 0;
}

int ctrl_getTemp(int32_t *temp_p)
{
    memcpy(temp_p, &gHwSetting.temp, sizeof(int32_t) * 3);
    return 0;
}

int ctrl_getOsc(int32_t *osc)
{
    osc[0] = gHwSetting.oscOffset;
    return 0;
}

int ctrl_getOscAdjMode(int32_t *adjMode)
{
    adjMode[0] = gHwSetting.oscAutoAdjMode;
    return 0;
}

int ctrl_getTrigInMode(int32_t *trigInMode)
{
    trigInMode[0] = gHwSetting.trigInMode;
    return 0;
}

int ctrl_getFreq(int64_t *freq_p)
{
    freq_p[0] = gHwSetting.txFreq;
    freq_p[1] = gHwSetting.rxFreq;
    return 0;
}

int ctrl_getAttTx(int32_t *att)
{
    memcpy(att, &gHwSetting.txAtt_dB, sizeof(int32_t) * 8);
    return 0;
}

int ctrl_getAttRx(int32_t *att)
{
    memcpy(att, &gHwSetting.rxGain_dB, sizeof(int32_t) * 8);
    return 0;
}

int ctrl_getTrigOut(int32_t *trigOutPara)
{
    if (trigOutPara != NULL)
    {
        memcpy(trigOutPara, &gHwSetting.trigOutPara, sizeof(gHwSetting.trigOutPara));
        memcpy(trigOutPara + 4, &gHwSetting.trigOutPara2, sizeof(gHwSetting.trigOutPara2));
    }
    return 0;
}

int ctrl_getGpsStatus(uint32_t *gpsStatus_p)
{
    gpsStatus_p[0] = gHwSetting.gpsValidFlag;
    gpsStatus_p[1] = gHwSetting.gpsPosLati;
    gpsStatus_p[2] = gHwSetting.gpsPosLongi;
    gpsStatus_p[3] = (gHwSetting.gpsTime >> 16) & 0xff;
    gpsStatus_p[4] = (gHwSetting.gpsTime >> 8) & 0xff;
    gpsStatus_p[5] = (gHwSetting.gpsTime >> 0) & 0xff;

    return 0;
}

int ctrl_getGpsCnt(int64_t *gpsCnt_p)
{
    memcpy(gpsCnt_p, &gHwSetting.gpsCnt, sizeof(int64_t) * 4);
    return 0;
}

int ctrl_getTrigInCnt(int64_t *trigInCnt_p)
{
    memcpy(trigInCnt_p, &gHwSetting.trigCnt, sizeof(int64_t) * 4);
    return 0;
}

int ctrl_getCaliTiming(int trx, int32_t *timing)
{
    if (trx)
    {
        memcpy(timing, &gHwSetting.caliTimingTx, sizeof(int32_t) * 8);
    }
    else
    {
        memcpy(timing, &gHwSetting.caliTimingRx, sizeof(int32_t) * 8);
    }
    return 0;
}

int ctrl_getCaliCoef(int trx, int32_t *coef)
{
    if (trx)
    {
        memcpy(coef, &gHwSetting.caliCoefTx, sizeof(int32_t) * 8);
    }
    else
    {
        memcpy(coef, &gHwSetting.caliCoefRx, sizeof(int32_t) * 8);
    }
    return 0;
}
/////////////////////////////////////////////////////////////////////////////
static PC_MSG_SET_HW gDpdkCtrl[128];
static volatile int gCtrlSendCnt = 0;
int ctrl_msgSend(PC_MSG_SET_HW *pp, int delay)
{
    pp->ethType = 2222;
    memcpy(&gDpdkCtrl[gCtrlSendCnt % 128], pp, sizeof(PC_MSG_SET_HW));
    gCtrlSendCnt++;
    return 0;
};
void *dpdk_callback_check_ctrl(uint64_t rxSeqN)
{
    // 每slot检测一次，可修改频次，可修改检测/发射控制帧时刻，但不能太频繁。
    if ((rxSeqN % 128) == 0)
    {
        static int sendCnt = 0;
        static int waitCnt = 0;
        if ((gCtrlRecvCnt != gCtrlSendCnt))
        {
            if(sendCnt == gCtrlRecvCnt)
            {
                PC_MSG_SET_HW *pp = &gDpdkCtrl[sendCnt % 128];

                sendCnt++;
                waitCnt = 0;
                //printf("dpdk: ctrl send cnt=%d,%d; recv cnt %d, tx gain %x, rxgain %x\r\n", gCtrlSendCnt, sendCnt, gCtrlRecvCnt, pp->txAtt_dB[0], pp->rxGain_dB[0]);
                return pp;
            }
            else if(sendCnt == gCtrlRecvCnt + 1)
            {
                waitCnt++;
                if (gDpdkCtrl[gCtrlRecvCnt % 128].rebootHw == 0x69542918) return NULL;
                if ((waitCnt % 1000) == 0 && waitCnt <= 5000) {
                    PC_MSG_SET_HW *pending = &gDpdkCtrl[gCtrlRecvCnt % 128];
                    printf("CTRL_RETRY req=%d attempt=%d\n", pending->reqId, waitCnt/1000);
                    return pending;
                }
                if (waitCnt == 6000) printf("CTRL_TIMEOUT req=%d\n",gDpdkCtrl[gCtrlRecvCnt % 128].reqId);
 
            }
        }
    }

    return NULL;
}
#if 0
void *dpdk_callback_check_ctrl(uint64_t rxSeqN)
{
    static int delay = 0;
    if (delay <= 0)
    {
        static int sendCnt = 0;
        if (sendCnt != gCtrlSendCnt) // 注意全局变量，在不同线程访问的同步问题。
        {
            delay = 100;
            PC_MSG_SET_HW *pp = &gDpdkCtrl[sendCnt % 128];
            sendCnt++;
            return pp;
        }
    }
    else
    {
        delay--;
    }

    return NULL;
}
#endif

static PC_MSG_SET_HW gDpdkCtrlRx[128];
void dpdk_callback_update_ctrl_by_hw(void *pData)
{
    PC_MSG_SET_HW *ack = (PC_MSG_SET_HW *)pData;
    int expected = gDpdkCtrl[gCtrlRecvCnt % 128].reqId;
    printf("CTRL_ACK req=%d expected=%d header=%x tail=%x cmd=%x\n",ack->reqId,expected,ack->header,ack->tail,ack->cmd);
    if (gCtrlRecvCnt >= gCtrlSendCnt || ack->reqId != expected || ack->header != CTRL_MSG_HEADER || ack->tail != CTRL_MSG_TAIL || ack->cmd != CTRL_MSG_ID_SET_HW) return;
    memcpy(&gDpdkCtrlRx[gCtrlRecvCnt % 128], pData, sizeof(PC_MSG_SET_HW));
    gCtrlRecvCnt++;

    PC_MSG_SET_HW *pH = (PC_MSG_SET_HW *)pData;
    if (pH->cmd == CTRL_MSG_ID_SET_HW)
    {
        memcpy(&gHwSetting, pH, sizeof(PC_MSG_SET_HW));

        static int firstFlag = 0;
        if (firstFlag == 0)
        {
            firstFlag = 1;
            printf("dpdk:ctrl_recv_first board=%d; dna=0x%08x 0x%08x; version=%d, %d; clk=%d;rate=%d; gCtrlRecvCnt %d\r\n",
                pH->boardId, pH->fpgaDna[0], pH->fpgaDna[1], pH->hwVersion, pH->FpgaVersion, pH->clockMode, pH->dataRate, gCtrlRecvCnt);
        }
                    printf("ctrl_recv: temp=%d; %d,%d; clc mode %d, freq=%ld,%ld; tx_att=%d,%d,%d,%d,  %d,%d,%d,%d; rxGain=%d,%d,%d,%d,  %d,%d,%d,%d; osc=%d; rate %d\r\n",
                pH->temp[0], pH->temp[1], pH->temp[2], pH->clockMode, pH->txFreq, pH->rxFreq,
                pH->txAtt_dB[0], pH->txAtt_dB[1], pH->txAtt_dB[2], pH->txAtt_dB[3], pH->txAtt_dB[4], pH->txAtt_dB[5], pH->txAtt_dB[6], pH->txAtt_dB[7],
                pH->rxGain_dB[0], pH->rxGain_dB[1], pH->rxGain_dB[2], pH->rxGain_dB[3], pH->rxGain_dB[4], pH->rxGain_dB[5], pH->rxGain_dB[6], pH->rxGain_dB[7], pH->oscOffset, pH->dataRate);

        }
    return;
}

int onCmdSetHw(void *setMsg, void *recvMsg)
{
    int sockCntRx = gCtrlRecvCnt;
    ctrl_msgSend(setMsg, 0);

    int tryTimes = 100;
    while (tryTimes-- > 0)
    {
        if (sockCntRx != gCtrlRecvCnt)
        {
            memcpy(recvMsg, &gDpdkCtrlRx[sockCntRx % 128], sizeof(PC_MSG_SET_HW));
            return sizeof(PC_MSG_SET_HW);
        }

        struct timespec req = {.tv_sec = 0, .tv_nsec = 10000};
        nanosleep(&req, NULL); // 10us
    }
    return 0;
}
////////////////////////////////////////////////////////////////////////////////////////////////
static volatile uint64_t gSlotIdxRx = 0;
static int gPackNumPerSlot = 30;
/********************************
 * 驱动线程调用，每收到一个数据包（2048采样点）调用一次；
 * 函数的参数为包序号（每包加1，一直递增），和log数据
 */
int dpdk_callBack_slot_notify(uint64_t rxSeqN, int *logBuf)
{
    if ((rxSeqN % gPackNumPerSlot) == 0)
    {
        gSlotIdxRx = rxSeqN / gPackNumPerSlot;

        if (0) // gSlotIdxTx < rxSlotIdx) // 在驱动线程内检测，当前用户进程写到哪里了。
        {
            // printf("tx data write late txSlot=%d, rxSlot=%d\r\n", gSlotIdxTx, rxSlotIdx);
        }

        if ((gSlotIdxRx % 65536) == 0)
        {
            printf("dpdklib: log rx total=%d; maxRx=%02d; free=%d; seqN=0x%08x;\r\n", logBuf[0], logBuf[1], logBuf[2], logBuf[3]);

            logBuf[0] = 0; // 光口1 接收到的包个数
            logBuf[1] = 0; // 光口1 单次最大包个数
            logBuf[2] = 0; // 光口1 free run 次数
            logBuf[3] = 0; // 光口1 当前帧号
        }
    }

    return 0;
}

/********************************
 * 用户线程调用，与dpdk_callBack_slot_notify相对应
 */
uint64_t usr_get_slot_number()
{
    return gSlotIdxRx;
}

/* Explicit diagnostic entry only; never invoked by ordinary radio startup.
 * No retry of a reboot request, no saveDefault, and no flash/upgrade command. */
int migration_request_rf_restart(void) {
    if (gCtrlRecvCnt != gCtrlSendCnt) return -1;
    if (gHwSetting.boardId != 4 || gHwSetting.hwVersion != 82605) return -2;
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    pp->rebootHw = 0x69542918;
    return ctrl_msgSend(pp,0);
}

void dpdk_debug_tx_control(const void *data) {
    const PC_MSG_SET_HW *p=data;
    printf("TX_CONTROL req=%d header=%x tail=%x enable=%u reboot=%x txfreq=%ld rxfreq=%ld txatt=%x rxgain=%x\n",
           p->reqId,p->header,p->tail,p->writeEnable,p->rebootHw,p->txFreq,p->rxFreq,p->txAtt_dB[0],p->rxGain_dB[0]);
}
