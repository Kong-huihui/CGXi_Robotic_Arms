#ifndef GNB_CONTROL_STATE_ABI_H
#define GNB_CONTROL_STATE_ABI_H
#include <stdint.h>
#include <stddef.h>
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
_Static_assert(offsetof(PC_MSG_SET_HW,header)==0,"header ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,cmd)==4,"cmd ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,reqId)==8,"reqId ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,writeEnable)==12,"writeEnable ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,hwVersion)==16,"hwVersion ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,boardId)==20,"boardId ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,FpgaVersion)==24,"FpgaVersion ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,ethType)==28,"ethType ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,rebootHw)==32,"rebootHw ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,saveDefault)==36,"saveDefault ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,ipAddr)==40,"ipAddr ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,deviceSleep)==44,"deviceSleep ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,clockMode)==48,"clockMode ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,dataRate)==52,"dataRate ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,rfCaliMode)==56,"rfCaliMode ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,oscAutoAdjMode)==60,"oscAutoAdjMode ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,trigInMode)==64,"trigInMode ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,oscOffset)==68,"oscOffset ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,pad2)==72,"pad2 ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,fpgaDna)==80,"fpgaDna ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,temp)==100,"temp ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,txAtt_dB)==112,"txAtt_dB ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,rxGain_dB)==144,"rxGain_dB ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,caliCoefRx)==176,"caliCoefRx ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,caliCoefTx)==208,"caliCoefTx ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,caliCoefModifiedTx)==240,"caliCoefModifiedTx ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,caliCoefModifiedRx)==244,"caliCoefModifiedRx ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,freqModifiedTx)==248,"freqModifiedTx ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,freqModifiedRx)==252,"freqModifiedRx ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,txFreq)==256,"txFreq ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,rxFreq)==264,"rxFreq ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,gpsCnt)==272,"gpsCnt ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,trigCnt)==304,"trigCnt ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,trigOutPara)==336,"trigOutPara ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,trigOutPara2)==352,"trigOutPara2 ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,caliTimingRx)==368,"caliTimingRx ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,caliTimingTx)==400,"caliTimingTx ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,caliTimingModifiedTx)==432,"caliTimingModifiedTx ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,caliTimingModifiedRx)==436,"caliTimingModifiedRx ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,gpsValidFlag)==440,"gpsValidFlag ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,gpsTime)==444,"gpsTime ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,gpsPosLati)==448,"gpsPosLati ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,gpsPosLongi)==452,"gpsPosLongi ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,pad3)==456,"pad3 ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,uartLenWrite)==496,"uartLenWrite ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,uartLenRead)==500,"uartLenRead ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,uartData)==504,"uartData ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,pad4)==608,"pad4 ABI offset");
_Static_assert(offsetof(PC_MSG_SET_HW,tail)==1132,"tail ABI offset");
_Static_assert(sizeof(PC_MSG_SET_HW)==1136,"gNB control ABI size");
#endif
