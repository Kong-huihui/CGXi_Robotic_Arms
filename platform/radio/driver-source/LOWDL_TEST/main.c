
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
#include "dpdkrf_if.h"

#define FRAME_SAMPLE_NUM 1228800
#define SLOT_PER_FRAME 20
#define SLOT_SAMPLE_NUM 61440


extern int32_t gDpdkBufRx[][FRAME_SAMPLE_NUM];
int32_t tempBuf[SLOT_SAMPLE_NUM]; 
////////////////////////////////////////////////////////////////////////////////////
static char shellcmd[100] = {0};
#define TXSEQLEN 256
int32_t gTxSeq[TXSEQLEN+16];
int32_t gDpdkBufTx_temp[4][FRAME_SAMPLE_NUM] __attribute__((aligned(8)));
int cmd_check(int argc, char *argv[])
{
	int flag = 0;
	
	if(argc <= 1)
	    return 0;
	for (int i=1; i<argc; i++)
	{
		if (strncmp(argv[i], "-c", 2) == 0)
		{
		   if (i+1 < argc)
		   {
				int64_t freq = atol(argv[i+1]);
				trx_dpdkrf_setFreq(freq, freq, 0);
				printf("set freq %ld\n", freq);
				i++;
		   }
		}
		else if (strncmp(argv[i], "rxgain", 6) == 0)
		{
			if (i+1 < argc)
			{
				int gain = atoi(argv[i+1]);
				trx_dpdkrf_gainRx(gain, gain, gain, gain, 0);
				printf("set rxGain_dB %d\n", gain);
				i++;
			}
		}
		else if (strncmp(argv[i], "txgain", 6) == 0)
		{
			if (i+1 < argc)
			{
				int gain = atoi(argv[i+1]);
				trx_dpdkrf_gainTx(gain, gain, gain, gain, 0);
				printf("set txAtt_dB %d\n", gain);
				i++;
			}
		}
		else if (strncmp(argv[i], "allon", 5) == 0)
		{
            flag = 1;   
		}
		sleep(1);
	}
	return flag;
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
    double peak[64];
    int maxI = 0;
    double maxV = 0;
    for (int i = 0; i < 32; i++)
    {
        correlate(gTxSeq+16, data + i, peak + i * 2, TXSEQLEN);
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

int test_dpdkrf_trx(__attribute__((unused)) void *arg)
{
	uint64_t rxtimestamp;
	uint8_t *tx_buff[4];
	uint8_t *rx_buff[4];
	int slotCnt =  0;
	//int slotSampls = SLOT_SAMPLE_NUM;
	int burstSampls = 2048;
	int burstsFrame = 600; // s300 = 1228800/4096, 300 = 1228800/2048
	int adv = 7;
    int ts = 0;
	int rxpos;

	printf("+++++++++++++get shell cmd:%s ++++++++++++\r\n", shellcmd);

	while (1)
	{
		trx_dpdkrf_read(&rxpos, burstSampls, &rxtimestamp, 4);
	    if ((ts + adv)%(burstsFrame*10)  == 0)
		{
			for (int i = 0; i < 4; i++)
			{
				tx_buff[i] = (uint8_t *)&gTxSeq;
				//rx_buff[i] = (uint8_t *)&gDpdkBufRx_temp[i][(ts%SLOT_PER_FRAME)*slotSampls];
			}
		     trx_dpdkrf_write(tx_buff, burstSampls, rxtimestamp + burstSampls*adv, 4);
		}
#if 1
        if ((ts >20000) && ((ts % (burstsFrame * 100)) == 0))
		{
			int maxI;
			double maxV;
			static int antid = 0;
			maxI = searchPeak(gDpdkBufRx[antid], &maxV);
			printf("antid %d, maxI %d, maxV %.0f \n", antid, maxI, maxV);
			antid++;
			if (antid >=4)
			   antid = 0;
#if 0
            printf("begin to dump\n");
			memcpy(tempBuf, gDpdkBufRx[0], SLOT_SAMPLE_NUM*4);
			FILE *fp1 = fopen("rfdata_v4_ant0.bin", "wb");
			fwrite(tempBuf, 4, SLOT_SAMPLE_NUM, fp1);
			//fwrite(gDpdkBufRx[0], 4, FRAME_SAMPLE_NUM, fp1);
			fclose(fp1);

			printf("end, write file ok ++++++++++++++++++++++++\r\n");
			usleep(50000);
			exit(0);
#endif
		}
#endif
		ts++;
	    if (slotCnt >= 1280 * 1024 * 1024)
		    slotCnt = 0;
	}


}

int test_dpdkrf_trx_all(__attribute__((unused)) void *arg)
{
	uint64_t rxtimestamp;
	uint8_t *tx_buff[4];
	uint8_t *rx_buff[4];
	int slotCnt =  0;
	int slotSampls = SLOT_SAMPLE_NUM;
    int ts = 0;
	int rxpos;

	printf("+++++++++++++get shell cmd:%s ++++++++++++\r\n", shellcmd);

	while (1)
	{
		for (int i = 0; i < 4; i++)
		{
			tx_buff[i] = (uint8_t *)&gDpdkBufTx_temp[i][((ts+2)%SLOT_PER_FRAME)*SLOT_SAMPLE_NUM];
		}
		trx_dpdkrf_read(&rxpos, SLOT_SAMPLE_NUM, &rxtimestamp, 4);
	    trx_dpdkrf_write(tx_buff, SLOT_SAMPLE_NUM, rxtimestamp + SLOT_SAMPLE_NUM*2, 1);

#if 1
        if ((ts >20000) && ((ts % (SLOT_PER_FRAME * 100)) == 0))
		{
#if 0
            printf("begin to dump\n");
			memcpy(tempBuf, gDpdkBufRx[0], SLOT_SAMPLE_NUM*4);
			FILE *fp1 = fopen("rfdata_v4_ant0.bin", "wb");
			fwrite(tempBuf, 4, SLOT_SAMPLE_NUM, fp1);
			//fwrite(gDpdkBufRx[0], 4, FRAME_SAMPLE_NUM, fp1);
			fclose(fp1);

			printf("end, write file ok ++++++++++++++++++++++++\r\n");
			usleep(50000);
			exit(0);
#endif
		}
#endif
		ts++;
	    if (slotCnt >= 1280 * 1024 * 1024)
		    slotCnt = 0;
	}


}

////////////////////////////////////////////////////////////////////////////////////////////////////////////////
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



int main(int argc, char *argv[])
{
	if (argc >= 2)
	{
		strcpy(shellcmd, argv[1]);
		printf("shellcmd is %s\n", argv[1]);
	}

   printf("argc %d, %s %s\n", argc, argv[0], argv[1]);

	printf("sine wave\n");
	genSineWave(3.84e6, 122.88e6, 0x7fff, TXSEQLEN, gTxSeq+16);
    genSineWave(3.84e6, 122.88e6, 0x7fff, FRAME_SAMPLE_NUM, &gDpdkBufTx_temp[0][0]);

    char *argvv[3] = {"rf","-c", "0xFc"};
	int argcc = 3;

	if (rte_eal_init(argcc, argvv) < 0)
	{
		rte_exit(EXIT_FAILURE, "Error with EAL init\n");
		return -1;
	}

	dpdk_device_start(3,4, 50000, 4, 4);
	
    trx_dpdkrf_getInfo(0);
	sleep(1);
	int ret = cmd_check(argc, argv);
	if (ret == 0)
	{
		rte_eal_remote_launch(test_dpdkrf_trx, argv, 5);
	}
	else
	{
		rte_eal_remote_launch(test_dpdkrf_trx_all, argv, 5);
	}

	rte_eal_mp_wait_lcore();

	while(1)
	{
		usleep(1000);
	}
}
