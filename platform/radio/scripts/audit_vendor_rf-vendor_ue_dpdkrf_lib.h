
#ifndef DPDKRF_H
#define DPDKRF_H
#include <stdint.h>
#include <unistd.h>
#include <semaphore.h>

#define SAMPLE_PER_PACKAGE 960
#define PACKAGE_PER_FRAME 1280
#define FRAME_SAMPLE_NUM (SAMPLE_PER_PACKAGE * PACKAGE_PER_FRAME)
#define SLOT_PER_FRAME 20
#define SLOT_SAMPLE_NUM (SAMPLE_PER_PACKAGE * PACK_NUM_PER_DATA_INT)

#define PACK_NUM_PER_DATA_INT 64
/////////////////////////////////////////////////////////////////////////////////////////////
#define CTRL_MSG_HEADER 0x12345678
#define CTRL_MSG_TAIL 0xA5A5A5A5
#define CTRL_MSG_ID_SET_HW 0x11111111
#define CTRL_MSG_ID_UPGRADE 0x22222222
#define CTRL_MSG_ID_DATA_REQ 0x88888888
#define CTRL_MSG_ID_DATA 0x99999999
typedef struct
{
	uint32_t header;
	uint32_t cmd;

	int32_t hwVersion;	 // 这几个值靠前放，不要动位置，便于上位机获取硬件信息，并根据硬件做不同选择；
	int32_t FpgaVersion; // 固件版本
	int32_t boardId;	 // 高 8bit = 51-将低24bit作为新值；
	int32_t oscOffset;	 // 高 8bit = 51-将低16bit作为新值；

	int64_t txFreq;		  // unit is Hz; 大于1e6有效。工作频点，修改频率立即生效。
	int64_t rxFreq;		  // unit is Hz; 大于1e6有效。
	int32_t txAtt_dB[4];  // 高 8bit = 51-将低16bit作为新值；
	int32_t rxGain_dB[4]; // 高 8bit = 51-将低16bit作为新值；

	int32_t exAmp_en[4]; // 51 enable; 31-disable; 其余无效，前2个对应2片9371的发射；后2个对应2片9371接收；
	int32_t pad2[8];
	int32_t caliCoefRx[4];
	int32_t caliCoefTx[4];

	int32_t caliCoefFlag;	// 51 -set RX; 91-setTx;
	int32_t debugMode;		// 51-normal work； 31-digital loop back mode. 71-stop. 81-restart. 91-calibrate radio。
	int32_t dataRate;		// 58-8x;54-4x;52-2x; 51 -1x;
	int32_t radioKeepAlive; // 高 8bit = 51, 低16bit作为新值，rf ailve time after fiber stop.

	int32_t rfCaliMode;	 // 51 auto, 31 always off, 91 -always on; 默认auto模式，即频率变化超过200M校准，否则不校准；
	int32_t clockMode;	 // 51-任意频点，灵活; 31-整数频点，高精度;	只改变保存结果，重启生效；
	int32_t saveDefault; // 51 将当前参数存储到硬件，作为默认参数；注意不要老是调用此函数，FLASH有写次数限制。
	int32_t dataReqId;	 // 本条消息当做dataReq的确认消息使用时，对应的req消息的ID。

	int32_t trigOutPara[4];	// [en, period, width; offset];	en=51-> enable; en=31->disable;
	int32_t	trigInMode;		// 高 8bit = 51, 0-no trig,free run;  1-trig in; 2-gps;
	int32_t	rebootHw;		// rebootHw = 0x69542918 and  debugMode=3824, will reboot hardware;
	int32_t	ipAddr;			// 高 8bit = 51, 低8bit为IP末尾byte。只在（saveDefault=51）时有效，只改变保存结果，重启生效；
	int32_t	oscAutoAdjMode;	// 高 8bit = 51, 低16bit有效；3581-gps；3582-trig IN； 3583-auto（GPS和trig，哪个有信号用哪个）； other-无自动校准；
	int32_t	pad1[2];

	uint64_t gpsCnt[4];	 // 晶振每秒钟周期数；
	uint64_t trigCnt[4];	 // 晶振每秒钟周期数；
	uint32_t fpgaDna[4]; // 板卡dna，只读；
	int32_t ethType;	 // 1111 - eth; 2222-fiber
	int32_t pad[7];

	int32_t temp[4]; // 硬件温度：zynq， 9371-A，9371-B；
	char info[64];	 //

	uint32_t crc;
	uint32_t tail;
} PC_MSG_SET_HW;

#define HEADER_LEN_FOR_UDP 42 // 14(eth header) + 20(IP header) + 8(UDP header)
#define USER_CTRL_INFO_BYTES 8
struct ST_DEV_CFG
{
	int fd;
	int enable;

	uint32_t localip;
	uint8_t localmac[6];	//RTE_ETHER_ADDR_LEN
	uint16_t localport;

	uint32_t dstip;
	uint8_t dstmac[6];	//RTE_ETHER_ADDR_LEN
	uint16_t dstport;

	int nSampPerPack;
	int nPackPerFrame;
	int samplsPerFrame;
	int phyTotalLen;
	uint8_t phyHeader[64];

	int32_t *rxBuf[2];
	int32_t *txBuf[2];

	struct rte_mempool *tx_mp;
	struct rte_mempool *rx_mp;
};

/**
 * init dpdk parameter, start dpdk thread.
 * @param tx_buff
 * 	二维指针，指向4个天线的发射数据buffer。每个buffer应可存储FRAME_SAMPLE_NUM个数据
 * @param rx_buff
 * 	二维指针，指向4个天线的接收数据buffer。
 * @param dpdkLoopCoreId
 *   core ID at which dpdk thread run.
 * @param startDelay_us
 *   dpdk thread start delay, unit is us.
 * @return
 *   -
 */
extern int g_packs_per_slot;
extern int g_packs_per_frame;
extern int g_frame_samples_num;
extern int g_slot_samples_num;
extern int64_t g_trigCntDiff;

void Dpdk_device_init(int32_t **tx_buff, int32_t **rx_buff, int dpdkLoopCoreId, int startDelay);
/**
 * 驱动回调函数，在接收到整slot的数据后，驱动调用这个函数.函数内容可由用户改写。
 * @param rxSlotIdx
 * 	当前slot号，由驱动传入
 * @param logBuf
 * 	驱动log，用于显示驱动运行信息。
 * @return
 *   - 0
 */
int dpdk_callBack_slot_notify(uint64_t rxSeqN, int *logBuf);

/**
 * 驱动回调函数，判断是否有控制帧需要发送。
 * 此函数调用非常频繁，函数内不能做过多处理
 * @param rxSeqN
 * 	当前接收到的包序号，可用于计算slot号和frame号，帮助判断逻辑
 * @return
 *  - 若不需要发射控制帧，返回NULL
 * 	- 若需要发射控制帧，则返回控制帧数据地址
 */
void *dpdk_callback_check_ctrl(uint64_t rxSeqN);

/**
 * 驱动回调函数，在接收到控制帧后，调用此函数处理控制帧数据。
 * @param pData
 * 	接收到的数据buffer，只读
 * @return
 *   - 0
 */
void dpdk_callback_update_ctrl_by_hw(void *pData);

void *getCtrlMsg();
void setCtrlMsg(PC_MSG_SET_HW *msg);
void setCtrlFreq(int64_t txF, int64_t rxF);
void setCtrlOsc(int offset);
void setCtrlGainTx(int *att_dB);
void setCtrlGainRx(int *att_dB);
void setCoefRx(int32_t *caliCoefRx);
void setDataRate(int32_t dataRate);
int getDataRate(void);
int setClc(int val);
void resetCoefRx();
void resetCoefTx();
void setTrigPara(int enPara, int period, int len, int offset, int enTig, int mode);
void setOscAutoAdjMode(int autoMode);
int checkMsgRecv();
#endif // DPDKRF_H