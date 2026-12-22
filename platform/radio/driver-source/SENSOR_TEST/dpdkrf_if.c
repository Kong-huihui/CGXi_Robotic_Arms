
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
#include "dpdkrf_if.h"


extern int64_t lastFrameIdxRx[2];
extern int64_t lastFrameIdxTx[2];
uint64_t slot0_timestamp = 0;
int gloopBackDataDelay = 1460;
int32_t gDpdkBufTx[4][FRAME_SAMPLE_NUM] __attribute__((aligned(8)));
int32_t gDpdkBufRx[4][FRAME_SAMPLE_NUM] __attribute__((aligned(8)));

double clock_gettime_slot;
struct timespec time_start;
struct timespec time_stop;

double clock_gettime_slot1;
struct timespec time_start1;
struct timespec time_stop1;

int delay_cnt[10] = {0};
int wait_cnt[10] = {0};

uint64_t txtime_late = 0;
int txlate_cnt = 0;
int txlate_cnt1 = 0;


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

int32_t trx_dpdkrf_read(int *rx_pos, uint32_t nsamps, uint64_t *timestamp, int cc)
{
	static int isStart = 0;
	static int rx_addr_offet  =0;
	static uint64_t rx_stamps_old = 0;

    static uint64_t slot_id = -1;
	int cnt  = 0;
	static int readtimes = 0;
		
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
		   slot_id = (lastFrameIdxRx[0] / PACK_NUM_PER_DATA_INT);
		   usleep(20);		   
		}
        
		rx_stamps_old =  (slot_id)  * PACK_NUM_PER_DATA_INT * SAMPLE_PER_PACKAGE;;
		slot0_timestamp = rx_stamps_old;
		printf("first slot 0: g_rcv_packs %ld,  slot_id %ld, timestamp %lu\n", lastFrameIdxRx[0], slot_id, slot0_timestamp);
	}
    while (((lastFrameIdxRx[0]+1) * SAMPLE_PER_PACKAGE) < (rx_stamps_old + nsamps))
	{
		// wait data rcv
		//susleep(1);
		cnt++;
		__sync_synchronize();
	}
    
	*timestamp = rx_stamps_old;
	rx_stamps_old += nsamps;

	*rx_pos = rx_addr_offet;
    rx_addr_offet += nsamps;
    if (rx_addr_offet >= FRAME_SAMPLE_NUM)
	{
        rx_addr_offet = rx_addr_offet - FRAME_SAMPLE_NUM;
		slot0_timestamp = rx_stamps_old - rx_addr_offet;
		
		//printf("slot_id %ld\n", slot_id);
	}
	slot_id++;	
#if 1
	uint64_t curStamp = (lastFrameIdxRx[0]+1) * SAMPLE_PER_PACKAGE;
	static int kk_max = 0;
	//if ((curStamp  - rx_stamps_old > SLOT_SAMPLE_NUM) )
	if ((curStamp  - rx_stamps_old > 4096) )
	{
		int kk = (curStamp - rx_stamps_old)/4096;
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
	//if ((slot_id%20000) == 0)
	readtimes++;
	if ((slot_id%300000) == 0)
	{
		printf("slot_id %ld, g_rcv_packs %ld (%ld) diff %ld, cnt %d, delaySLot 1~10  %d %d %d %d %d %d %d %d %d %d (%d), readtimes %d, txadv %ld, cnt %d,%d\n", 
		slot_id, lastFrameIdxRx[0], lastFrameIdxRx[1], curStamp - rx_stamps_old, cnt, 
		delay_cnt[0], delay_cnt[1],delay_cnt[2],delay_cnt[3],delay_cnt[4],delay_cnt[5],delay_cnt[6],delay_cnt[7],delay_cnt[8],delay_cnt[9], kk_max,readtimes,
		txtime_late, txlate_cnt, txlate_cnt1);
	}	
	#endif
	return nsamps;
}

int32_t trx_dpdkrf_write(uint8_t **buff, int nsamps, uint64_t timestamp, int cc)
{

	uint64_t pos;
	int txaddr_offset;
	static int cnt = 0;
	int nsamps_left = 0;

	if (timestamp < slot0_timestamp)
	{
		printf("error: timestamp (%lu) < slot0_timestamp (%lu)", timestamp, slot0_timestamp);
	}
	
	txaddr_offset = timestamp - slot0_timestamp - gloopBackDataDelay; 
	if (txaddr_offset >= FRAME_SAMPLE_NUM)
	   txaddr_offset -= FRAME_SAMPLE_NUM;
	
	if ((txaddr_offset > FRAME_SAMPLE_NUM) || (txaddr_offset < 0))
	{
		printf("error: txaddr_offset %d, slot0_timestamp (%lu), timestamp (%lu)\n", txaddr_offset, slot0_timestamp, timestamp);
		return 0;
	}

	if (txaddr_offset + nsamps >= FRAME_SAMPLE_NUM)
	{
       nsamps_left = txaddr_offset + nsamps - FRAME_SAMPLE_NUM;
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
	txtime_late =  timestamp  - lastFrameIdxTx[0] * SAMPLE_PER_PACKAGE;
	if ( txtime_late < 0)
	{
		printf("tx data is late %ld\n", txtime_late);
		txlate_cnt++;
	}
	else if ( txtime_late < 256)
	{
		printf("tx data is close to late %ld\n", txtime_late);
		txlate_cnt1++;
	}

	return nsamps;
}

void trx_dpdkrf_gainRx(int g1, int g2, int g3, int g4, int op)
{
    int gain_dB[4];

	gain_dB[0] = g1;
	gain_dB[1] = g2;
	gain_dB[2] = g3;
	gain_dB[3] = g4;

	setCtrlGainRx(gain_dB);
	return;
}
void trx_dpdkrf_gainTx(int g1, int g2, int g3, int g4, int op)
{
	int att_dB[4];
	att_dB[0] = g1;
	att_dB[1] = g2;
	att_dB[2] = g3;
	att_dB[3] = g4;
	setCtrlGainTx(att_dB);
	return;
}
void trx_dpdkrf_setFreq(int64_t freqRx, int64_t freqTx, int op)
{
	setCtrlFreq(freqTx, freqRx);
	return;
}

void trx_dpdkrf_getInfo(int op)
{
	setCtrlMsg(NULL);
}

void trx_dpdkrf_setOsc(int Oscoffset, int op)
{
	return;
}

void trx_dpdkrf_setCoef(int32_t * coef)
{
	setCoefRx(coef);
	return;
}


/////////////////////////////////////////////////////////////////////////////

void dpdk_device_start(int dpdkLoopCoreId0, int dpdkLoopCoreId1, int startDelay, int antTxNum, int antRxNum)
{
    int32_t *tx_buff[4];
	int32_t *rx_buff[4];

	memset(gDpdkBufTx, 0, sizeof(gDpdkBufTx));
    memset(gDpdkBufRx, 0, sizeof(gDpdkBufTx));
	
	tx_buff[0] = &gDpdkBufTx[0][0];
	tx_buff[1] = &gDpdkBufTx[1][0];
	tx_buff[2] = &gDpdkBufTx[2][0];
	tx_buff[3] = &gDpdkBufTx[3][0];

	rx_buff[0] = &gDpdkBufRx[0][0];
	rx_buff[1] = &gDpdkBufRx[1][0];
	if (antRxNum > 2)
	{
		rx_buff[2] = &gDpdkBufRx[2][0];
		rx_buff[3] = &gDpdkBufRx[3][0];
	}
	else
	{
		rx_buff[2] = NULL;
		rx_buff[3] = NULL;
	}
	Dpdk_device_init(tx_buff, rx_buff, dpdkLoopCoreId0, startDelay );

    printf("dpdk_device_start, ant tx %d, rx %d\n", antTxNum, antRxNum);

    return ;
}