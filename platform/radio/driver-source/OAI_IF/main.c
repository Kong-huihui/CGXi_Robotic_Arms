
#include <rte_string_fns.h>
#include <rte_spinlock.h>
#include <time.h> /** For SLEEP **/
#include <getopt.h>
#include <stdio.h>
#include <arpa/inet.h>
#include <sys/time.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <math.h>
#include <pthread.h>
#include <semaphore.h>
#include <string.h>
#include "../dpdkrf_lib.h"
#include "dpdkrf_if.h"
#include "../drv_if.h"


int32_t gDpdkBufTx_temp[8][FRAME_SAMPLE_NUM] __attribute__((aligned(8)));
int32_t gDpdkBufRx_temp[8][FRAME_SAMPLE_NUM] __attribute__((aligned(8)));
static int gSlotIdxRx = -1;
static int gSlotIdxTx = -1;
extern int g_slot_samples_num;

#define TXSEQLEN 256
int32_t gTxSeq[TXSEQLEN+16];

#include "udp_server.h"

#define TX_TIME_ADVANCE_SAMPLE (SAMPLE_PER_PACKAGE * 2)

static char shellcmd[100] = {0};
static int32_t gTestBuf[FRAME_SAMPLE_NUM * 256];
static int gTestCnt = 0;
int g_argc = 0;
int64_t g_user_freq_hz = 0;   /* freq from -c (Hz), 0 = not set, use HW current */

static int gTmpBuf[1024 * 64];
int datarate = 1;
int drawSlot = 1;
int frameCnt = 0;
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
    double peak[2000*4];
    int maxI = 0;
    double maxV = 0;
    for (int i = 0; i < 1000; i++)
    {
        correlate(gTxSeq, data + i+g_slot_samples_num, peak + i * 2, TXSEQLEN);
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

int cmd_check(int argc, char *argv[])
{
	int flag = 0;

	if (argc <= 2)
	    return flag;
	sleep(1);
	for (int i=1; i<argc; i++)
	{
		#if 0
		if (strncmp(argv[i], "-sweep", 6) == 0)
		{
			int nfreq = atoi(argv[i+1]);
			if (nfreq != 10 && nfreq != 20) {
				printf("sweep: num_freqs must be 10 or 20, got %d\n", nfreq);
				nfreq = 10;
			}
			g_mode             = MODE_SWEEP;
			g_sweep_count      = nfreq;
			g_sweep_freq_idx   = 0;
			printf("sweep mode: count=%d, step=100 MHz (freq from -c or HW)\n", nfreq);
			i += 1;
		}
			else if (strncmp(argv[i], "-ant", 4) == 0)
			{
				int nant = atoi(argv[i+1]);
				if (nant < 1 || nant > 4) {
					printf("ant mode: num_ants must be 1..4, got %d\n", nant);
					nant = 4;
				}
				g_mode             = MODE_ANTENNA;
				g_antenna_count    = nant;
				printf("antenna mode: antennas=%d (freq from -c or HW)\n", nant);
				i += 1;
			}
		
		else if (strncmp(argv[i], "-c", 2) == 0)
		#endif
		if (strncmp(argv[i], "-c", 2) == 0)
		{
		   int64_t freq = atol(argv[i+1]);
		   g_user_freq_hz = freq;
		   trx_dpdkrf_setFreq(freq, freq,1);
		   printf("set freq %.3f MHz\n", freq / 1e6);
		   i++;
		}
		else if (strncmp(argv[i], "rxgain", 6) == 0)
		{
            int rxgain[8];
			rxgain[0] = atoi(argv[i+1]);;
			rxgain[1] = rxgain[0];
			rxgain[2] = rxgain[0];
			rxgain[3] = rxgain[0];
			rxgain[4] = rxgain[0];
			rxgain[5] = rxgain[0];
			rxgain[6] = rxgain[0];
			rxgain[7] = rxgain[0];
	        trx_dpdkrf_gainRx(rxgain, 0xFF);
			printf("set rxGain_dB %d\n", rxgain[0]);
			i++;
		}
		else if (strncmp(argv[i], "txgain", 6) == 0)
		{
            int att_dB[8];
			att_dB[0] = atoi(argv[i+1]);;
			att_dB[1] = att_dB[0];
			att_dB[2] = att_dB[0];
			att_dB[3] = att_dB[0];
			att_dB[4] = att_dB[0];
			att_dB[5] = att_dB[0];
			att_dB[6] = att_dB[0];
			att_dB[7] = att_dB[0];
	        trx_dpdkrf_gainTx(att_dB, 0xFF);
			printf("set txAtt_dB %d\n", att_dB[0]);
			i++;
		}
#if 0		
		else if (strncmp(argv[i], "clk", 3) == 0)
		{
            int val;
			val = atoi(argv[i+1]);;
			printf("set clk %d\n", val);
			setClc(val);
			i++;
		}
#endif			
		sleep(1);
	}
#if 0
	/* assign frequency to mode-specific variables (handles -c before/after mode) */
	if (g_mode == MODE_SWEEP) {
		if (g_user_freq_hz != 0) {
			g_sweep_start_freq = g_user_freq_hz;
			g_sweep_target_freq = g_user_freq_hz;
		} else {
			g_sweep_start_freq = 0;   /* sentinel */
			g_sweep_target_freq = 0;
		}
		g_sweep_freq_idx   = 0;
		g_freq_confirmed   = 0;
	} else if (g_mode == MODE_ANTENNA) {
		if (g_user_freq_hz != 0) {
			g_antenna_freq = g_user_freq_hz;
		} else {
			g_antenna_freq = 0;        /* sentinel */
		}
		g_freq_confirmed = 0;
	}
	/* MODE_NORMAL: no freq setup needed */
#endif
	return flag;
}

int test_dpdkrf_trx(__attribute__((unused)) void *arg)
{
	uint64_t rxtimestamp;
	uint8_t *tx_buff[8];
	uint8_t *rx_buff[8];
	int slotCnt     = -20;
	int ts          = 0;
	int sweep_state = 0;   // 0=wait config, 1=sending data
	int sweep_ts0   = 0;   // ts value when sweep_state started
	int ant_send_cnt = 0;  // throttle counter for antenna mode
#if 0
	printf("+++++++++++++get shell cmd:%s ++++++++++++\r\n", shellcmd);
	printf("mode: %s, sweep_count=%d, start_freq=%.0f MHz, ant_count=%d\n",
	       g_mode == MODE_NORMAL ? "NORMAL" :
	       g_mode == MODE_SWEEP  ? "SWEEP"  : "ANTENNA",
	       g_sweep_count, g_sweep_start_freq / 1e6, g_antenna_count);
#endif
	while (1)
	{
		for (int i = 0; i < 8; i++)
		{
			tx_buff[i] = (uint8_t *)&gDpdkBufTx_temp[i][((ts+2)%SLOT_PER_FRAME)*g_slot_samples_num];
			rx_buff[i] = (uint8_t *)&gDpdkBufRx_temp[i][(ts%SLOT_PER_FRAME)*g_slot_samples_num];
		}
		trx_dpdkrf_read(rx_buff, g_slot_samples_num, &rxtimestamp, 8);
	    trx_dpdkrf_write(tx_buff, g_slot_samples_num, rxtimestamp + g_slot_samples_num*2, 4);

		slotCnt++;
		if ((slotCnt < 10) && (slotCnt > 0))
		   printf("slotCnt %d, rxtimestamp %ld\n", slotCnt, rxtimestamp);
		

		if (slotCnt == -10) // 发控制帧，读回硬件参数
		{
			ctrl_update(NULL);
		}

		if (slotCnt < 0)
		{
			continue;
		}

		/* ── Frequency sweep state machine ──────────────────────────── */
#if 0
		if (g_mode == MODE_SWEEP) {
			/* ===== SWEEP MODE ===== */
			if (sweep_state == 0) {
				/* waiting for HW frequency confirmation */
				if (g_freq_confirmed) {
					g_freq_confirmed = 0;
					sweep_state = 1;
					sweep_ts0   = ts;
					printf("sweep: freq %d (%.3f MHz) confirmed, "
					       "sending IQ for 5s\n",
					       g_sweep_freq_idx,
					       g_sweep_target_freq / 1e6);
				}
			} else {
				/* sending IQ data — trigger every slot 1 */
				if ((ts % SLOT_PER_FRAME == drawSlot)&&(frameCnt >= 500)) {
					udp_send_slot_data(drawSlot, rxtimestamp,
					                   g_sweep_freq_idx, 0,
					                   g_sweep_target_freq);
				    drawSlot++;
					if(drawSlot == 20)
					 drawSlot = 0;
					frameCnt = 0;
				}
				frameCnt++;
				/* 5s timer: 10000 ts * 0.5ms = 5s */
				if (ts - sweep_ts0 >= SWEEP_DURATION_TS) {
					/* move to next frequency */
					g_sweep_freq_idx =
					    (g_sweep_freq_idx + 1) % g_sweep_count;
					g_sweep_target_freq = g_sweep_start_freq +
					    (int64_t)g_sweep_freq_idx * SWEEP_STEP_HZ;
					g_freq_confirmed = 0;
					sweep_state = 0;
					printf("sweep: switch to freq %d (%.3f MHz)\n",
					       g_sweep_freq_idx,
					       g_sweep_target_freq / 1e6);
					setCtrlFreq(g_sweep_target_freq,
					            g_sweep_target_freq);
				}
			}
			} else if (g_mode == MODE_ANTENNA){
				/* ===== ANTENNA MODE ===== */
				/* wait for initial freq confirmation */
				/* send IQ from ALL antennas at the same timestamp */
					if (ant_send_cnt >= 500 &&
					    (ts % SLOT_PER_FRAME) == drawSlot) {
						ant_send_cnt = 0;
						for (int a = 0; a < g_antenna_count; a++) {
							udp_send_slot_data(drawSlot, rxtimestamp,
							                   0, a,
							                   g_antenna_freq);
						}
						drawSlot++;
						if (drawSlot >= 20)
							drawSlot = 0;
					}
					ant_send_cnt++;
					/* check if Python requested a freq change */
				}
#endif
			else if ((ts >10000) && ((ts % (SLOT_PER_FRAME * 100)) == 2))
			{
	#if 1
				int maxI;
				double maxV;
				static int ii = 0;
				maxI = searchPeak(&gDpdkBufRx_temp[ii][0], &maxV);
				printf("ant %d, maxI %d, maxV %.0f \n", ii, maxI-0, maxV);
				ii++;
				if (ii >=8)
				ii = 0;
	#endif

				#if 0	
				char name[100];
				strcat(name, "rfdata_v3_ant0.bin");
				FILE *fp1 = fopen("rfdata_v3_ant0.bin", "wb");
				fwrite(&gDpdkBufRx_temp[0][0], 4, FRAME_SAMPLE_NUM, fp1);
				fclose(fp1);
				fp1 = fopen("rfdata_v3_ant2.bin", "wb");
				fwrite(&gDpdkBufRx_temp[2][0], 4, FRAME_SAMPLE_NUM, fp1);
				fclose(fp1);
				printf("end, write file ok ++++++++++++++++++++++++\r\n");
				usleep(50000);
				exit(0);
				#endif
			}

		if (slotCnt == 10)
		{
			printf("slotCnt %d\n", slotCnt);

		}

		if ((ts % (SLOT_PER_FRAME * 8)) == 1)
		{
			if (strncmp(shellcmd, "data", 4) == 0)
			{
				int logLen = 4096 * 8;
				int delay = 100;
				gTestCnt++;
				if (gTestCnt >= delay)
				{
					memcpy(&gTestBuf[(gTestCnt - delay) * logLen], &gDpdkBufRx_temp[3][1000], logLen * 4);

					if (gTestCnt == (delay + 128))
					{
						char name[100];
						strcpy(name, shellcmd);
						strcat(name, ".bin");
						FILE *fp1 = fopen(name, "wb");
						fwrite(&gTestBuf[0], 4, logLen * 128, fp1);
						fclose(fp1);
						printf("end, write file ok %s++++++++++++++++++++++++\r\n", name);
						usleep(50000);
						exit(0);
					}
				}
			}
		}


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

    g_argc = argc;


    memset(gDpdkBufTx_temp, 0, sizeof(gDpdkBufTx_temp));
   #if 0
#if 1
    printf("sine wave, g_slot_samples_num %d\n", g_slot_samples_num);
    genSineWave(3.84e6, 122.88e6, 0x7fff, TXSEQLEN, gTxSeq);
    //genSineWave(3.84e6, 122.88e6, 0x7fff, TXSEQLEN, &gDpdkBufTx_temp[0][16]);
	genSineWave(3.84e6*4, 122.88e6, 0x7fff, TXSEQLEN, &gDpdkBufTx_temp[0][g_slot_samples_num]);
  	//genSineWave(3.84e6, 122.88e6, 0x7fff, FRAME_SAMPLE_NUM, &gDpdkBufTx_temp[1][0]);
	//genSineWave(3.84e6, 122.88e6, 0x1fff, FRAME_SAMPLE_NUM - SLOT_SAMPLE_NUM, &gDpdkBufTx_temp[2][0]);
	//genSineWave(3.84e6, 122.88e6, 0x7fff, FRAME_SAMPLE_NUM, &gDpdkBufTx_temp[3][0]);
#else
	FILE *fp1 = fopen("ssb_tx_time_2599140000_485_100.am", "rb");
	if (fp1 == NULL)
	{
		printf("open file chirp.bin failed, exit\r\n");
		exit(0);
	}
	int n = fread(&gDpdkBufTx_temp[0][0], 4, FRAME_SAMPLE_NUM, fp1);
	//for (int ii=1; ii<20; ii++)
	//{
	//	memcpy(&gDpdkBufTx_temp[0][ii * 61440], &gDpdkBufTx_temp[0][0], 4 * 61440);
	//}

	fclose(fp1);
	printf("load data\n");
#endif
#endif

    char *argvv[3] = {"rf","-c", "0xFc"};
	int argcc = 3;

	if (rte_eal_init(argcc, argvv) < 0)
	{
		rte_exit(EXIT_FAILURE, "Error with EAL init\n");
		return -1;
	}

	for (int i=1; i<argc; i++)
	{
		if (strncmp(argv[i], "rate", 6) == 0)
		{
            datarate = atoi(argv[i+1]);;
			printf("set datarate %d\n", datarate);
		}
	}

	dpdk_device_start(3,3, 50000, 8, 8, datarate,0);

	int flag = cmd_check(g_argc, argv);
	printf("sine wave, g_slot_samples_num %d\n", g_slot_samples_num);
    genSineWave(3.84e6, 122.88e6, 0x7fff, TXSEQLEN, gTxSeq);
    //genSineWave(3.84e6, 122.88e6, 0x7fff, TXSEQLEN, &gDpdkBufTx_temp[0][16]);
	genSineWave(3.84e6, 122.88e6, 0x7fff, TXSEQLEN, &gDpdkBufTx_temp[0][g_slot_samples_num]);

	//printf("sine wave, g_slot_samples_num %d\n", g_slot_samples_num);
    //genSineWave(3.84e6*4, 122.88e6, 0x7fff, g_slot_samples_num, &gDpdkBufTx_temp[0][0]);
	//genSineWave(3.84e6*4, 122.88e6, 0x3fff, g_slot_samples_num, &gDpdkBufTx_temp[0][g_slot_samples_num *5]);
#if 0
	if (g_mode != MODE_NORMAL) {
	/* init UDP sender */
	udp_sender_init();
	}

	/* mode summary (frequency already set in cmd_check) */
	if (g_mode == MODE_SWEEP) {
		printf("sweep mode: start=%.3f MHz, count=%d\n",
		       g_sweep_start_freq / 1e6, g_sweep_count);
	} else if (g_mode == MODE_ANTENNA) {
		printf("antenna mode: freq=%.3f MHz, count=%d\n",
		       g_antenna_freq / 1e6, g_antenna_count);
	} else {
		printf("normal mode (no IQ data to Python)\n");
	} 
	pthread_t cfg_tid;
	/* start UDP config receiver thread */
	if (g_mode != MODE_NORMAL) {
		
		pthread_create(&cfg_tid, NULL, udp_cfg_thread, NULL);
	}
#endif
	rte_eal_remote_launch(test_dpdkrf_trx, argv, 5);

	rte_eal_mp_wait_lcore();

#if 0
	if (g_mode != MODE_NORMAL) {
	g_cfg_running = 0;
	udp_sender_close();
	
	pthread_join(cfg_tid, NULL);
	}
#endif
	while(1)
	{
		usleep(1000);
	}
}
