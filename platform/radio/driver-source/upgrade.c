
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
#include "dpdkrf_lib.h"

static int32_t gDpdkBufTx[4][FRAME_SAMPLE_NUM] __attribute__((aligned(8)));
static int32_t gDpdkBufRx[4][FRAME_SAMPLE_NUM] __attribute__((aligned(8)));

int dpdk_callBack_slot_notify(uint64_t rxSeqN, int *logBuf)
{
	return 0;
}
int setTxData(int ant, int startP, int len, int32_t *buf)
{
	return 0;
}
/////////////////////////////////////////////////////////////////////////////
typedef struct
{
	uint32_t header;  // 0x12345678
	uint32_t cmdType; //
	int32_t op;
	int32_t idx;
	uint8_t data[6144];
	uint32_t crc;
	uint32_t tail; // 0xA5A5A5A5
} STRUCT_CTRL_UPGRADE;

static uint8_t binFileData[1024 * 1024 * 32];
static int fileLen = 0;

static uint8_t dataPackage[16384];

static int fileCntSend = 0;
static int fileCntRecv = 0;

void *dpdk_callback_check_ctrl(uint64_t rxSeqN)
{
	if ((rxSeqN % 16384) == 0)
	{
		if ((fileCntRecv == fileCntSend) && (fileLen > 10000))
		{
			STRUCT_CTRL_UPGRADE *pp = dataPackage;
			pp->header = CTRL_MSG_HEADER;
			pp->tail = CTRL_MSG_TAIL;
			pp->cmdType = CTRL_MSG_ID_UPGRADE;
			pp->crc = 0;
			if ((fileCntSend < fileLen) && (fileCntSend >= 0))
			{
				pp->op = 31; // copy data;
				pp->idx = fileCntSend;
				memcpy(pp->data, binFileData + fileCntSend, 6144);
				fileCntSend += 6144;

				return dataPackage;
			}
			else if ((fileCntSend >= fileLen))
			{
				printf("file trans ok, burning FLASH!!\r\n");				
				pp->op = 51; // copy data;
				pp->idx = fileLen;
				fileCntSend = -1;
				return dataPackage;
			}
		}
	}

	return NULL;
}

void dpdk_callback_update_ctrl_by_hw(void *pData)
{
	STRUCT_CTRL_UPGRADE *pp = pData;
	if ((pp->header == CTRL_MSG_HEADER) && (pp->tail == CTRL_MSG_TAIL) && (pp->cmdType == CTRL_MSG_ID_UPGRADE))
	{
		if (pp->idx == fileLen)
		{
			printf("FLASH burning ok\r\n");
			exit(0);
		}
		else if (fileCntRecv == pp->idx)
			fileCntRecv += 6144;
		else
			printf("ctrl recv error A\r\n");
	}
	else
		printf("ctrl recv error B\r\n");

	int t = fileCntRecv / 6144;
	if ((t % 50) == 0)
	{
		double ff = fileCntRecv;
		ff = ff / fileLen;
		ff = ff * 100;
		printf("dpdk:upgrade fileLen=%d; %d; curent = %2.1f; cnt=%d\r\n", fileLen, fileCntRecv, ff, t);
	}

	return;
}
////////////////////////////////////////////////////////////////////////////////////
int main(int argc, char *argv[])
{
	if (argc == 2)
	{
		FILE *fp = fopen(argv[1], "rb");
		if (fp == NULL)
		{
			printf("file name error, can't open file:%s\r\n", argv[1]);
			exit(0);
		}

		fseek(fp, 0, SEEK_END);
		fileLen = ftell(fp);
		rewind(fp);
		fread(binFileData, 1, fileLen, fp);

		fclose(fp);
		printf("*******************************************\r\n\r\n");
		printf("read %d byte from file %s;\r\n\r\n", fileLen, argv[1]);
		printf("*******************************************\r\n\r\n");
	}
	else
	{
		printf("para error, please assign file name\r\n");
		exit(0);
	}

	if (rte_eal_init(argc, argv) < 0)
	{
		rte_exit(EXIT_FAILURE, "Error with EAL init\n");
		return -1;
	}

	int32_t *tx_buff[4];
	int32_t *rx_buff[4];

	for (int i = 0; i < 4; i++)
	{
		tx_buff[i] = &gDpdkBufTx[i][0];
		rx_buff[i] = &gDpdkBufRx[i][0];
	}

	Dpdk_device_init(tx_buff, rx_buff, 3, 5000);

	rte_eal_mp_wait_lcore();
}
