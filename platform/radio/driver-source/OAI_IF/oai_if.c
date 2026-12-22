#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#define DPDKRF_TX_GEN_DEFINE
#include "../vendor_rf_tx_generation.h"

#include <rte_string_fns.h>
#include <rte_spinlock.h>
#include <time.h> /** For SLEEP **/
#include <getopt.h>
#include <stdio.h>
#include <arpa/inet.h>
#include <sys/time.h>
#include <math.h>
#include <pthread.h>
#include <semaphore.h>
#include <rte_memcpy.h>
#include "../dpdkrf_lib.h"
#include "../drv_if.h"
#include "dpdkrf_if.h"
#define DPDKRF_GNB_SISO_COPY_DEFINE
#include "../vendor_rf_siso_copy.h"
#define DPDKRF_QUIET_HOTPATH_DEFINE
#include "../vendor_rf_quiet_hotpath.h"



extern int64_t lastFrameIdxRx[2];
extern int64_t lastFrameIdxTx[2];
uint64_t slot0_timestamp = 0;
int gloopBackDataDelay = 0;
//int gloopBackDataDelay = 1460;
/* 8 天线驱动(dpdkrf_lib.c 用 rxSeqN&7/txSeqN&7 索引 0~7),缓冲必须是 8 行;
 * 若只给 4 行,dpdk_dataPack 会从越界的 txBuf[4..7] 读数据导致段错误 */
int32_t gDpdkBufTx[8][FRAME_SAMPLE_NUM+SAMPLE_PER_PACKAGE] __attribute__((aligned(8)));
int32_t gDpdkBufRx[8][FRAME_SAMPLE_NUM] __attribute__((aligned(8)));


int g_packs_per_slot = 30;
int g_frame_samples_num = 1228800;
int g_slot_samples_num =  61440;
int g_packs_per_frame = 600;


double clock_gettime_slot;
struct timespec time_start;
struct timespec time_stop;

double clock_gettime_slot1;
struct timespec time_start1;
struct timespec time_stop1;

int delay_cnt[10] = {0};
int wait_cnt[10] = {0};

int64_t txtime_late = 0;
int txlate_cnt = 0;
int txlate_cnt1 = 0;

extern int16_t g_osc;

#define TXSEQLEN 256
#define USELEN 3000
int32_t gTxSeq1[TXSEQLEN];
int32_t gTempBuf[USELEN];
#define NR_TIMESPEC_TO_DOUBLE_US(nr_t)   ( ( (double)nr_t.tv_sec * 1000000 ) + ( (double)nr_t.tv_nsec / 1000 ) )
struct timespec  nr_get_timespec_diff(
       struct timespec *start,
       struct timespec *stop )
{
   struct timespec  result;

 if ( ( stop->tv_nsec - start->tv_nsec ) < 0 ) {
    result.tv_sec = stop->tv_sec - start->tv_sec - 1;
    result.tv_nsec = stop->tv_nsec - start->tv_nsec + 1000000000;
 }
 else {
 result.tv_sec = stop->tv_sec - start->tv_sec;
 result.tv_nsec = stop->tv_nsec - start->tv_nsec;
 }

 return result;
}

static int correlate(int32_t *s1, int32_t *s2, double *result, int len)
{
    double real = 0;
    double imag = 0;
    int16_t *p16a = (int16_t *)s1;
    int16_t *p16b = (int16_t *)s2;
    for (int i = 0; i < len; i++)
    {
        int rr = p16a[i * 2] * p16b[i * 2] + p16a[i * 2 + 1] * p16b[i * 2 + 1];
        int ii = p16a[i * 2] * p16b[i * 2 + 1] - p16a[i * 2 + 1] * p16b[i * 2];

        real += rr;
        imag += ii;
    }
    *result = real / len / 32768;
    *(result + 1) = imag / len / 32768;
    return 0;
}


static int searchPeak(int32_t *data, double *result)
{
    double peak[USELEN*2];
    int maxI = 0;
    double maxV = 0;
    for (int i = 0; i < USELEN-TXSEQLEN; i++)
    {
        correlate(gTxSeq1, data + i, peak + i * 2, TXSEQLEN);
        double rr = *(peak + i * 2);
        double ii = *(peak + i * 2 + 1);
		double aa = (rr * rr + ii * ii);
        if (aa > maxV)
        {
            maxV = aa;
            maxI = i;
        }
    }
    *result = maxV;
	return maxI;
}

int genSineWave(double freq, double sampleRate, int amp, int len, void *buf)
{
	double dF = 2 * 3.1415926535898 * (freq) / (sampleRate);
	int i;

	int16_t *p16 = buf;

	for (i = 0; i < len; i++)
	{
		p16[i * 2] = cos(dF * i) * amp;
		p16[i * 2 + 1] = sin(dF * i) * amp;
	}

	return 0;
}

int32_t trx_dpdkrf_read_temp(uint8_t **buff, uint32_t nsamps, uint64_t *timestamp, int cc)
{
	static int isStart = 0;
	static int rx_addr_offet  =0;
	static uint64_t rx_stamps_old = 0;

    static uint64_t slot_id = -1;
	int cnt  = 0;
	
	if (isStart == 0)
	{
		isStart = 1;

		while (lastFrameIdxRx[0] < 0)
		{
			// when receive the first ctrl packet, the rf data is right
			usleep(20);
		}

        while ((slot_id % SLOT_PER_FRAME) != 0)
		{
		   // put the slot 0 data to the buff of fisrt reading
		   slot_id = (lastFrameIdxRx[0] / g_packs_per_slot);
		   usleep(20);		   
		}
        
		rx_stamps_old =  (slot_id)  * g_packs_per_slot * SAMPLE_PER_PACKAGE;;
		slot0_timestamp = rx_stamps_old;
		printf("first slot 0: g_rcv_packs %ld,  slot_id %ld, timestamp %lu\n", lastFrameIdxRx[0], slot_id, slot0_timestamp);
	}
    while ((lastFrameIdxRx[0] * SAMPLE_PER_PACKAGE) < (rx_stamps_old + nsamps))
	{
		// wait data rcv
		//usleep(20);
		__sync_synchronize();
		cnt++;
	}

    int nsamps_left = 0;
	if (rx_addr_offet + nsamps >= g_frame_samples_num)
	{ 
        nsamps_left = rx_addr_offet + nsamps - g_frame_samples_num;
	}

	*timestamp = rx_stamps_old;
	rx_stamps_old += nsamps;
    rx_addr_offet += nsamps;
	if (rx_addr_offet >= g_frame_samples_num)
	{
        rx_addr_offet = nsamps_left;
		slot0_timestamp = rx_stamps_old - nsamps_left;
	}
	slot_id++;
	

	return nsamps;
}

int32_t trx_dpdkrf_read(uint8_t **buff, uint32_t nsamps, uint64_t *timestamp, int cc)
{
    dpdkrf_gnb_siso_copy_require_cc(cc,"RX");

	static uint64_t g_seqn = 0;
	static uint64_t r_seqn = 0;
	static int isStart = 0;
	static int rx_addr_offet  =0;
	static uint64_t rx_stamps_old = 0;

    static uint64_t slot_id = -1;
	int cnt  = 0;
		
    clock_gettime(CLOCK_REALTIME,&time_start);
	if (isStart == 0)
	{
		isStart = 1;

		while (lastFrameIdxRx[0] < 0)
		{
			// when receive the first ctrl packet, the rf data is right
			usleep(20);
		}

        while ((slot_id % (SLOT_PER_FRAME*100) ) != 0)
		{
		   // put the slot 0 data to the buff of fisrt reading
		   slot_id = (lastFrameIdxRx[0] / g_packs_per_slot);
		   usleep(20);		   
		}
        
		rx_stamps_old =  (slot_id)  * g_packs_per_slot * SAMPLE_PER_PACKAGE;;
		slot0_timestamp = rx_stamps_old;
		printf("first slot 0: g_rcv_packs %ld,  slot_id %ld, timestamp %lu\n", lastFrameIdxRx[0], slot_id, slot0_timestamp);
	}
    while ((lastFrameIdxRx[0] * SAMPLE_PER_PACKAGE) < (rx_stamps_old + nsamps))
	{
		// wait data rcv
		//usleep(20);
		__sync_synchronize();
		cnt++;
	}

    int nsamps_left = 0;
	if (rx_addr_offet + nsamps >= g_frame_samples_num)
	{ 
        nsamps_left = rx_addr_offet + nsamps - g_frame_samples_num;
	}
	clock_gettime(CLOCK_REALTIME,&time_start1);
	for (int i = 0; i < cc; i++)
	{
		rte_memcpy((int32_t *)buff[i], &gDpdkBufRx[i][rx_addr_offet], (nsamps - nsamps_left) * 4);
	}
	clock_gettime(CLOCK_REALTIME,&time_stop1);
	if (nsamps_left > 0)
	{
		for (int i = 0; i < cc; i++)
		{
			memcpy((int32_t *)&buff[i][(nsamps - nsamps_left)*4], &gDpdkBufRx[i][0], (nsamps_left) * 4);
		}
		//printf("rx nsamps_left %d\n", nsamps_left);
	}
	*timestamp = rx_stamps_old;
	rx_stamps_old += nsamps;
    rx_addr_offet += nsamps;
	if (rx_addr_offet >= g_frame_samples_num)
	{
        rx_addr_offet = nsamps_left;
		slot0_timestamp = rx_stamps_old - nsamps_left;
	}
	slot_id++;
		
	clock_gettime(CLOCK_REALTIME,&time_stop ); 
    clock_gettime_slot = NR_TIMESPEC_TO_DOUBLE_US( nr_get_timespec_diff( &time_start, &time_stop ));   
    clock_gettime_slot1 = NR_TIMESPEC_TO_DOUBLE_US( nr_get_timespec_diff( &time_start1, &time_stop1 ));   
	
	//uint64_t curStamp = lastFrameIdxRx[0] * SAMPLE_PER_PACKAGE;
	//if ((slot_id %100) == 0)
	//printf("time %.2lf(%.2lf), diff %ld, cnt %d, rx_addr_offet %d\n",  clock_gettime_slot, clock_gettime_slot1, curStamp - rx_stamps_old, cnt, rx_addr_offet);
#if 1
	uint64_t curStamp = lastFrameIdxRx[0] * SAMPLE_PER_PACKAGE;
	static int kk_max = 0;
	if (curStamp  - rx_stamps_old > g_slot_samples_num)
	{
		int kk = (curStamp - rx_stamps_old)/g_slot_samples_num;
		if (kk > kk_max)
		{
		   kk_max = kk;	
		   if (kk_max > 10)	
		   printf("slot_id %ld, diff %ld, kk_max %d\n", slot_id, curStamp - rx_stamps_old, kk_max);
		}
		if (kk > 10)
		   kk = 10;
		delay_cnt[kk-1]++;

		//printf("frame %d %d, g_rcv_packs %ld stamp rcv %ld, read %ld, diff %ld,                 time %.2lf ( %.2lf) usec, cnt %d\n", 
		//frameCnt, slotCnt, g_rcv_packs[0], g_rcv_packs[0] * SAMPLE_PER_PACKAGE, rx_stamps_old, g_rcv_packs[0] * SAMPLE_PER_PACKAGE - rx_stamps_old, clock_gettime_slot, clock_gettime_slot1, count);
	}
	int temp = (int)clock_gettime_slot; 
	if (temp > 550)
	{
		int nn = (temp -500)/ 500;
		if (nn > 9)
		   nn = 9;
		wait_cnt[nn]++;
	}
	if ((slot_id%50000) == 0)
	{
		printf("slot_id %ld, g_rcv_packs %ld (%ld) diff %ld, cnt %d, time %.2lf(%.2lf) usec, delaySLot 1~10  %d %d %d %d %d %d %d %d %d %d (%d), wait SLot 1~10  %d %d %d %d %d %d %d %d %d %d, txadv %ld, cnt %d,%d\n", 
		slot_id, lastFrameIdxRx[0], lastFrameIdxRx[1], curStamp - rx_stamps_old, cnt, clock_gettime_slot, clock_gettime_slot1,
		delay_cnt[0], delay_cnt[1],delay_cnt[2],delay_cnt[3],delay_cnt[4],delay_cnt[5],delay_cnt[6],delay_cnt[7],delay_cnt[8],delay_cnt[9], kk_max,
		wait_cnt[0], wait_cnt[1],wait_cnt[2],wait_cnt[3],wait_cnt[4],wait_cnt[5],wait_cnt[6],wait_cnt[7],wait_cnt[8],wait_cnt[9], txtime_late, txlate_cnt, txlate_cnt1);
		ctrl_update();
	}	

	

	#endif
	return nsamps;
}

int32_t trx_dpdkrf_write(uint8_t **buff, int nsamps, uint64_t timestamp, int cc)
{
    dpdkrf_gnb_siso_copy_require_cc(cc,"TX");

	uint64_t pos;
	int txaddr_offset;
	static int cnt = 0;
	int nsamps_left = 0;

	if (timestamp < slot0_timestamp)
	{
		if (dpdkrf_hot_error_allow(DPDKRF_HOT_TX_TIMESTAMP,1,0))
		    printf("error: timestamp (%lu) < slot0_timestamp (%lu)", timestamp, slot0_timestamp);
	}
	
	txaddr_offset = timestamp - slot0_timestamp - gloopBackDataDelay;
	if (txaddr_offset >= g_frame_samples_num)
	   txaddr_offset -= g_frame_samples_num;
	
	if ((txaddr_offset > g_frame_samples_num) || (txaddr_offset < 0))
	{
		if (dpdkrf_hot_error_allow(DPDKRF_HOT_TX_BOUNDS,1,0))
		    printf("error: txaddr_offset %d, slot0_timestamp (%lu), timestamp (%lu)\n", txaddr_offset, slot0_timestamp, timestamp);
		return 0;
	}

	if (txaddr_offset + nsamps >= g_frame_samples_num)
	{
       nsamps_left = txaddr_offset + nsamps - g_frame_samples_num;
	}
    for (int i = 0; i < cc; i++)
	{
		memcpy(&gDpdkBufTx[i][txaddr_offset], (int32_t *)buff[i], (nsamps - nsamps_left) * 4);
	}
	if (nsamps_left > 0)
    {
		for (int i = 0; i < cc; i++)
		{
        	memcpy(&gDpdkBufTx[i][0], (int32_t *)&buff[i][(nsamps - nsamps_left)*4], (nsamps_left) * 4);
    	}
		//printf("tx nsamps left %d\n", nsamps_left);
	}
	if (cc>0) dpdkrf_gen_publish((unsigned)txaddr_offset,(unsigned)nsamps,timestamp,gloopBackDataDelay);
	txtime_late = (int64_t)timestamp - lastFrameIdxTx[0] * SAMPLE_PER_PACKAGE;
    if (getenv("DPDKRF_IQ_DIAGNOSTICS")) {
        static _Thread_local unsigned calls, late;
        static _Thread_local int64_t minimum = INT64_MAX, maximum = INT64_MIN;
        if (txtime_late < minimum) minimum = txtime_late;
        if (txtime_late > maximum) maximum = txtime_late;
        late += txtime_late < 0;
        if (++calls == 2000) {
            printf("DPDKRF_TX_MARGIN calls=%u late=%u min_samples=%ld max_samples=%ld current_samples=%ld nsamps=%d\n",
                   calls,late,minimum,maximum,txtime_late,nsamps);
            calls=late=0; minimum=INT64_MAX; maximum=INT64_MIN;
        }
    }
	if ( txtime_late < 0)
	{
		if (txlate_cnt < 8) printf("tx data is late %ld\n", txtime_late);
		txlate_cnt++;
	}
	else if ( txtime_late < g_slot_samples_num/8)
	{
		//printf("tx data is close to late %ld\n", txtime_late);
		txlate_cnt1++;
	}

	return nsamps;
}

void trx_dpdkrf_gainRx(int *gain, int mask)
{
   	ctrl_setAttRx(gain, mask);
	return;
}
void trx_dpdkrf_gainTx(int *att, int mask)
{
		ctrl_setAttTx(att, mask);
	return;
}
void trx_dpdkrf_setFreq(int64_t freqRx, int64_t freqTx, int op)
{
	ctrl_setFreq(freqTx, freqRx);
	return;
}

void trx_dpdkrf_getInfo(int op)
{
	ctrl_update(NULL);
}

#if 0
int trx_dpdkrf_setOsc(int Oscoffset, int op)
{
    if (checkMsgRecv())
	{
		g_osc += Oscoffset;
		if (abs(g_osc) < 2048)
		setCtrlOsc(g_osc);
		else if (g_osc > 2048)
		setCtrlOsc(2048);
		else if (g_osc < -2048)
		setCtrlOsc(-2048);
		return 0;
	}
	else
	{
		return -1;
	}
}
#endif
#if 0
void trx_dpdkrf_setTrigPara(int enPara, int period, int len, int offset, int enTig, int mode)
{
    setTrigPara(enPara, period, len, offset, enTig, mode);
	return;
}
#endif
/////////////////////////////////////////////////////////////////////////////

void dpdk_device_start(int dpdkLoopCoreId0, int dpdkLoopCoreId1, int startDelay, int antTxNum, int antRxNum, int dataRate, int attl)
{
    int32_t *tx_buff[8];
	int32_t *rx_buff[8];

	memset(gDpdkBufTx, 0, sizeof(gDpdkBufTx));
    memset(gDpdkBufRx, 0, sizeof(gDpdkBufRx));
	
	tx_buff[0] = &gDpdkBufTx[0][0];
	tx_buff[1] = &gDpdkBufTx[1][0];
	tx_buff[2] = &gDpdkBufTx[2][0];
	tx_buff[3] = &gDpdkBufTx[3][0];
	tx_buff[4] = &gDpdkBufTx[4][0];
	tx_buff[5] = &gDpdkBufTx[5][0];
	tx_buff[6] = &gDpdkBufTx[6][0];
	tx_buff[7] = &gDpdkBufTx[7][0];

	rx_buff[0] = &gDpdkBufRx[0][0];
	rx_buff[1] = &gDpdkBufRx[1][0];
	rx_buff[2] = &gDpdkBufRx[2][0];
	rx_buff[3] = &gDpdkBufRx[3][0];
	rx_buff[4] = &gDpdkBufRx[4][0];
	rx_buff[5] = &gDpdkBufRx[5][0];
	rx_buff[6] = &gDpdkBufRx[6][0];
	rx_buff[7] = &gDpdkBufRx[7][0];


#if 0
	setDataRate(dataRate);
#endif
	//if (dataRate == 1)
	//{
		//gloopBackDataDelay = 1460;
	//	gloopBackDataDelay = 2560;
	//}
	//else if (dataRate == 2)
	//{
	//	gloopBackDataDelay = 1420;
	//} 
	g_packs_per_slot = g_slot_samples_num/SAMPLE_PER_PACKAGE;
	g_packs_per_frame = FRAME_SAMPLE_NUM/SAMPLE_PER_PACKAGE;

	dpdkrf_gen_configure(g_frame_samples_num, SAMPLE_PER_PACKAGE, gloopBackDataDelay);
	dpdkrf_quiet_hotpath_configure();
	dpdkrf_gnb_siso_copy_configure(antTxNum,antRxNum,dataRate,attl);
	Dpdk_device_init(tx_buff, rx_buff, g_packs_per_frame, dpdkLoopCoreId0, startDelay );

	printf("dpdk_device_start 2026 0904 for cuphy, ant tx %d, rx %d, dataRate %d, loopdelay %d, attl %d\n", antTxNum, antRxNum, dataRate, gloopBackDataDelay, attl);

	//sleep(1);
	ctrl_update(NULL);
	int curRate = 0;
    /// attl: bit 0: loopbackdelay;  bit 1: osc

	//setCtrlOsc(-530);
	//printf("check trig\n");
	#if 0
	if ((((attl >> 1))&0x3) > 0)
	{  
		// set free run
		//setTrigPara(1, 0, 0, 0, 1, 0);
		//sleep(1);
		//3581-gps；3582-trig IN； 3583-auto
        int value = 3580+(((attl >> 1))&0x3);
		int cnt = 0;
		int cal_cnt = 0;
		int osc_old = 0;
		sleep(1);
		setOscAutoAdjMode(value);
		sleep(1);
		printf("start to cal... ver 0.0\n");
		while(1)
		{
			setCtrlMsg(NULL);
			sleep(2);
			int64_t offset = g_trigCntDiff - 122880000;
			#if 1
			if (abs(offset) < 2000)
			{
				if (abs(offset) < 10 )
				{
					if (abs(g_osc - osc_old) <= 4)
					   cal_cnt++;
					else
					   cal_cnt = 0;
					if (cal_cnt > 5)
					{
						printf("cal ok, cal cnt is %d \n", cal_cnt);			
					    break;
					}
				}
				#if 1
				else if (offset > 100)
				{
					int num = abs(offset/100);
					trx_dpdkrf_setOsc(-50*num, 0);
					cal_cnt = 0;
				}
				else if (offset < -100)
				{
					int num = abs(offset/100);
					trx_dpdkrf_setOsc(50*num, 0);
					cal_cnt = 0;
				}
				else if (offset > 10)
				{
				       int num = abs(offset/10);
					trx_dpdkrf_setOsc(-1*num, 0);
					cal_cnt = 0;
				}
				else if (offset < -10)
				{
					int num = abs(offset/10);
					trx_dpdkrf_setOsc(1*num, 0);
					cal_cnt = 0;
				}
				#endif
		    }
			#endif
			cnt += 2;
			//if ((cnt % 10) == 0)
			printf("wait time %d s, diff %lu, (%lu), ose old %d, new %d,  ~~~~~~  cal cnt %d\n", cnt, g_trigCntDiff, g_trigCntDiff-122880000, osc_old, g_osc, cal_cnt);
			osc_old = g_osc;

		}

		// set free run
		setTrigPara(0, 0, 0, 0, 1, 1);
    	sleep(1);
	}
	else if (((attl >> 4) & 0x01) == 1)
	{
	//	setOscAutoAdjMode(0);
		// set free run
	    setTrigPara(0, 0, 0, 0, 1, 0);
 		sleep(1);
		setCtrlOsc(-530);
	    printf("setCtrlOse -530\n");
	}
	#endif

    
	if ((attl & 0x01)== 0)
	{
		gloopBackDataDelay = 93;
	}
	else if ((attl & 0x01) == 1)
	{
		int frameCnt =  0;
		uint64_t rxtimestamp;
		tx_buff[0] = gTxSeq1;
		tx_buff[1] = NULL;
		tx_buff[2] = NULL;
		tx_buff[3] = NULL;

		printf("adjust loopbackdatadelay\n");
		//setDataRate(dataRate);
		//gloopBackDataDelay = 1424;
		sleep(1);
		genSineWave(3.84e6, 122.88e6, 0x7fff, TXSEQLEN, gTxSeq1);
	
	    //    setOscAutoAdjMode(0);
		while(1)
		{
			for (int slotId = 0; slotId < SLOT_PER_FRAME; slotId++)
			{
				trx_dpdkrf_read_temp(NULL, g_slot_samples_num, &rxtimestamp, 1);
				if (slotId  == SLOT_PER_FRAME -2)
					trx_dpdkrf_write((uint8_t **)tx_buff, TXSEQLEN, rxtimestamp + g_slot_samples_num*2, 1);
				if ((slotId == 0) && ((frameCnt % 10)== 9))
				{
					static int maxI_old = 0;
                    int maxI;
					double maxV;
					static int calCnt = 0;
					static int peakCnt = 0;

                    memcpy(gTempBuf, &gDpdkBufRx[0][1000], USELEN*4);
					maxI = searchPeak(gTempBuf, &maxV);
					calCnt++;
                    if (maxI == maxI_old)
					{
						peakCnt++;
						if ((peakCnt ==3) && (calCnt == 3))
						{
							gloopBackDataDelay = maxI+1000;
							printf("new lookbackdatadelay is %d\n", gloopBackDataDelay);
							return;
						}
					}
					else
					{
						calCnt = 0;
						peakCnt = 0;
						maxI_old = maxI;
					}
					printf("frameCnt %d, maxI %d, maxV %.0f , calCnt %d, peakCnt %d\n", frameCnt, maxI+1000, maxV, calCnt, peakCnt);
				}
			}
			frameCnt++;
		}
	}


	
    return ;
}
