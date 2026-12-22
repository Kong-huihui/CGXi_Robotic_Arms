
#include <rte_string_fns.h>
#include <rte_spinlock.h>
#include <rte_eal.h>
#include <time.h> /** For SLEEP **/
#include <getopt.h>
#include <stdio.h>
#include <arpa/inet.h>
#include <math.h>
#include <pthread.h>
#include <semaphore.h>
#include "dpdkrf_lib.h"
#include "drv_if.h"

#define PACKAGE_PER_FRAME 600
#define SLOT_NUM 20

int32_t *gDataBuffPtr_tx[8];
int32_t *gDataBuffPtr_rx[8];
int main_loop(__attribute__((unused)) void *arg)
{
	uint64_t slotCnt = 0;
	int cmdCnt = 0;
	while (1)
	{
		// 跨线程，跨core，可能会堵，长时间得不到调度，信号量累积；进而slot号不连续；
		uint64_t ts = usr_get_slot_number();
		if (ts != slotCnt)
		{
			if (((slotCnt + 1) != ts) && (slotCnt != -1))
			{
				printf("slot Cnt error, re-sync; slotCnt=%ld, ts=%ld\r\n", slotCnt, ts);
			}
			slotCnt = ts;

			if ((slotCnt % (65536 * 2)) == 0)
			{
				ctrl_update();
				int32_t temp[8];
				ctrl_getTemp(temp);
				printf("ctrl msg test: ts=%ld, temp=%d; cnt=%d\r\n", slotCnt, temp[0], cmdCnt);
				cmdCnt++;
			}
		}
	}
}

////////////////////////////////////////////////////////////////////////////////////////////////////////////////
extern int tskGuiSock(void *p);
int genSineWave(double freq, double sampleRate, int amp, int len, void *buf);
static int32_t gDpdkBufTx[8][SAMPLE_PER_PACKAGE * PACKAGE_PER_FRAME] __attribute__((aligned(8)));
static int32_t gDpdkBufRx[8][SAMPLE_PER_PACKAGE * PACKAGE_PER_FRAME] __attribute__((aligned(8)));
int main(int argc, char *argv[])
{
	char *argvv[3] = {"rf", "-c", "0xFc"};
	int argcc = 3;

	if (rte_eal_init(argcc, argvv) < 0)
	{
		rte_exit(EXIT_FAILURE, "Error with EAL init\n");
		return -1;
	}

	memset(gDpdkBufTx, 0, sizeof(gDpdkBufTx));

	for (int i = 0; i < 8; i++)
	{
		gDataBuffPtr_tx[i] = &gDpdkBufTx[i][0];
		gDataBuffPtr_rx[i] = &gDpdkBufRx[i][0];
	}

	genSineWave(3.84e6, 122.88e6, 0x7fff, SAMPLE_PER_PACKAGE * PACKAGE_PER_FRAME, gDataBuffPtr_tx[0]);
	// for (int i = 0; i < FRAME_SAMPLE_NUM; i++)
	//	gTmpBuf[i] = i%2048;

	printf("starting\n");

	Dpdk_device_init(gDataBuffPtr_tx, gDataBuffPtr_rx, PACKAGE_PER_FRAME, 3, 50000);

	rte_eal_remote_launch(main_loop, NULL, 5);

	rte_eal_remote_launch(tskGuiSock, NULL, 4);

	rte_eal_mp_wait_lcore();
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