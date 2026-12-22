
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

int32_t gDpdkBufRx_temp[4][2056];
extern int32_t gDpdkBufRx[][FRAME_SAMPLE_NUM];
extern int32_t gDpdkBufTx[][FRAME_SAMPLE_NUM];
int32_t tempBuf[SLOT_SAMPLE_NUM]; 
////////////////////////////////////////////////////////////////////////////////////
static char shellcmd[100] = {0};
#define TXSEQLEN 1024
int32_t gTxSeq[TXSEQLEN];
extern int gloopBackDataDelay;
extern int tskGuiSock(void *p);
int tskWaitSock(void *p);
extern void dataPlot(int tsNum, int antNum, int period, int32_t *ant1, int32_t *ant2, int32_t *ant3, int32_t *ant4);
extern void dataDump(int tsNum, int antNum, int period, int32_t *ant1, int32_t *ant2, int32_t *ant3, int32_t *ant4);
extern int caliRx(int tsNum, int32_t *ant1, int32_t *ant2, int32_t *ant3, int32_t *ant4, double *coefOut);

int period = 4;
int capAnts = 1;
extern int32_t g_coef[];
int g_calirx_flag = 0;
int g_out_flag = -1;
int dumpperiod = 50; // 100 * 10ms
int dumptimes = 30;
extern uint32_t cal_amp(int16_t *dataIn, int len);


int cmd_check(int argc, char *argv[])
{
	int flag = 0;
	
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
		else if (strncmp(argv[i], "capAnts", 7) == 0)
		{
			if (i+1 < argc)
			{
				int tt = atoi(argv[i+1]);
				if (tt == 1)
				{
					capAnts = 1;
				}
				else if (tt == 4)
				{
					capAnts = 4;
				}
				printf("capAnts %d (%d)\n", capAnts, tt);
				i++;
			}
		}
		else if (strncmp(argv[i], "period", 7) == 0)
		{
			if (i+1 < argc)
			{
				int tt = atoi(argv[i+1]);
				if (tt > 0)
				{
					period = tt;
				}

				printf("period %d (%d)\n", period, tt);
				i++;
			}
		}
		else if (strncmp(argv[i], "allon", 5) == 0)
		{
            flag = 1;   
		}
		else if (strncmp(argv[i], "calirx", 6) == 0)
		{
            g_calirx_flag = 1; 
			printf("cali rx...\n");  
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
        correlate(gTxSeq, data + i, peak + i * 2, TXSEQLEN);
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
	int burstSampls = SLOT_SAMPLE_NUM;
	int burstsFrame = 10; // s300 = 1228800/4096, 300 = 1228800/2048
	int adv = 7;
    int ts = 0;
	int rxpos;
	int idx = 0;

	printf("+++++++++++++get shell cmd:%s ++++++++++++\r\n", shellcmd);

	while (1)
	{
		trx_dpdkrf_read(&rxpos, burstSampls, &rxtimestamp, 4);

        dataPlot(ts, capAnts, period, (int32_t *)&gDpdkBufRx[0][gloopBackDataDelay], (int32_t *)&gDpdkBufRx[1][gloopBackDataDelay], (int32_t *)&gDpdkBufRx[2][gloopBackDataDelay], (int32_t *)&gDpdkBufRx[3][gloopBackDataDelay]);
		dataDump(ts, capAnts, period, (int32_t *)&gDpdkBufRx[0][gloopBackDataDelay], (int32_t *)&gDpdkBufRx[1][gloopBackDataDelay], (int32_t *)&gDpdkBufRx[2][gloopBackDataDelay], (int32_t *)&gDpdkBufRx[3][gloopBackDataDelay]);

		if ((g_calirx_flag == 1) && (ts > 1000) && ((ts % SLOT_PER_FRAME) == 0))
		{
			double coef[8];
			static int cnt = 0;

            memcpy(gDpdkBufRx_temp[0], &gDpdkBufRx[0][gloopBackDataDelay], 1024*4);
			memcpy(gDpdkBufRx_temp[1], &gDpdkBufRx[1][gloopBackDataDelay], 1024*4);
			memcpy(gDpdkBufRx_temp[2], &gDpdkBufRx[2][gloopBackDataDelay], 1024*4);
			memcpy(gDpdkBufRx_temp[3], &gDpdkBufRx[3][gloopBackDataDelay], 1024*4);
			
			if ((ts%(SLOT_PER_FRAME*1000)) == 0)
			 {
			 	int amp1 = cal_amp((int16_t *)&gDpdkBufRx_temp[0][0], 256);
			 	int amp2 = cal_amp((int16_t *)&gDpdkBufRx_temp[1][0], 256);
			 	int amp3 = cal_amp((int16_t *)&gDpdkBufRx_temp[2][0], 256);
			 	int amp4 = cal_amp((int16_t *)&gDpdkBufRx_temp[3][0], 256);

			 	printf("amp %d %d %d %d\n", amp1, amp2, amp3, amp4);
			 }
			int ff = caliRx(ts, &gDpdkBufRx_temp[0][0], &gDpdkBufRx_temp[1][0], &gDpdkBufRx_temp[2][0], &gDpdkBufRx_temp[3][0], coef);
			
			if (ff == 1)
			{
				static int16_t cfdata[8];
				int16_t *p16 = (int16_t *)g_coef;
				for (int i = 0; i < 4; i++)
				{
				 	double real = p16[i * 2] * coef[i * 2] - p16[i * 2 + 1] * coef[i * 2 + 1];
				 	double imag = p16[i * 2] * coef[i * 2 + 1] + p16[i * 2 + 1] * coef[i * 2];
				 	p16[i * 2] = real / 32767;
				 	p16[i * 2 + 1] = imag / 32767;
				}
				printf("cali ok. send coef = %d,%d; %d,%d; %d,%d; %d,%d; \r\n", p16[0], p16[1], p16[2], p16[3], p16[4], p16[5], p16[6], p16[7]);
				trx_dpdkrf_setCoef(g_coef);

			}

		}
		else
		{


#if 0
        if ((ts >2000) && ((ts % (burstsFrame * 100)) == 0))
		{
			int maxI;
			double maxV;		
			maxI = searchPeak((int32_t *)&gDpdkBufRx[idx][gloopBackDataDelay-10], &maxV);
			printf("ant %d, maxI %d, maxV %.0f \n", idx, maxI, maxV);
			idx++;
			if(idx >=4)
				idx = 0;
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
		}
		ts++;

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

	//printf("sine wave\n");
	//genSineWave(3.84e6, 122.88e6, 0x7fff, TXSEQLEN, gTxSeq+16);
    //genSineWave(3.84e6, 122.88e6, 0x7fff, FRAME_SAMPLE_NUM, &gDpdkBufTx_temp[0][0]);

    char *argvv[3] = {"rf","-c", "0xFc"};
	int argcc = 3;

	if (rte_eal_init(argcc, argvv) < 0)
	{
		rte_exit(EXIT_FAILURE, "Error with EAL init\n");
		return -1;
	}

	dpdk_device_start(3,4, 50000, 4, 4);

	FILE *fp1 = fopen("radar.bin", "rb");
		if (fp1 == NULL)
		{
			printf("open file radar.bin failed, exit\r\n");
			exit(0);
		}
		int n = fread(&gDpdkBufTx[0][0], 4, 1024, fp1);
		for (int i = 1; i < SLOT_PER_FRAME; i += 1)
		{
			int pos = i * SLOT_SAMPLE_NUM;
			memcpy(&gDpdkBufTx[0][pos], &gDpdkBufTx[0], 4 * 1024);
		}
		fclose(fp1);
		memcpy(gTxSeq, &gDpdkBufTx[0][0], 1024*4);

    trx_dpdkrf_getInfo(0);
	sleep(1);
	if (argc >= 2)
	{
		int ret = cmd_check(argc, argv);
	}

	
	rte_eal_remote_launch(test_dpdkrf_trx, argv, 5);
	rte_eal_remote_launch(tskWaitSock, argv, 6);
	rte_eal_remote_launch(tskGuiSock, argv, 7);
	rte_eal_mp_wait_lcore();

	//tskWaitSock(argv);
	while(1)
	{
		usleep(1000);
	}
}
