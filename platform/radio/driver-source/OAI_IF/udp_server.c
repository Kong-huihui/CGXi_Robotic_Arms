#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <pthread.h>
#include <stddef.h>

#include "../dpdkrf_lib.h"
#include "dpdkrf_if.h"
#include "udp_server.h"

/* ── external references from main.c / dpdkrf_lib ──────────────────────── */
extern int32_t gDpdkBufRx_temp[4][FRAME_SAMPLE_NUM];
extern int32_t gDpdkBufTx_temp[4][FRAME_SAMPLE_NUM];

/* ── UDP data sender state ─────────────────────────────────────────────── */
static int g_udp_sock = -1;
static struct sockaddr_in g_udp_dst;
static uint32_t g_udp_seq = 0;

int udp_sender_init(void)
{
	g_udp_sock = socket(AF_INET, SOCK_DGRAM, 0);
	if (g_udp_sock < 0) {
		printf("UDP sender: socket create failed\n");
		return -1;
	}
	int sendbuf = 256 * 1024;
	setsockopt(g_udp_sock, SOL_SOCKET, SO_SNDBUF, &sendbuf, sizeof(sendbuf));

	memset(&g_udp_dst, 0, sizeof(g_udp_dst));
	g_udp_dst.sin_family = AF_INET;
	g_udp_dst.sin_port   = htons(UDP_DST_PORT);
	inet_pton(AF_INET, UDP_DST_IP, &g_udp_dst.sin_addr);

	printf("UDP sender: init ok, dst=%s:%d, nsamp=%d\n",
	       UDP_DST_IP, UDP_DST_PORT, UDP_SEND_NSAMP);
	return 0;
}

void udp_send_slot_data(int slot, uint64_t rxts, int freq_idx, int ant_idx, int64_t freq_hz)
{
	if (g_udp_sock < 0) return;

	udp_rf_pkt_t pkt;
	int offset = slot * g_slot_samples_num;

	pkt.magic     = 0x52464441;
	pkt.freq_idx  = freq_idx;
	pkt.ant_idx   = ant_idx;
	pkt.timestamp = rxts;
	pkt.freq_hz   = freq_hz;

	int remaining = UDP_SEND_NSAMP;
	int pos = offset;
	while (remaining > 0) {
		int chunk = (remaining > UDP_SAMPS_PER_PKT) ?
		            UDP_SAMPS_PER_PKT : remaining;
		pkt.seq   = g_udp_seq++;
		pkt.nsamp = chunk;
		memcpy(pkt.data,
		       &gDpdkBufRx_temp[ant_idx][pos],
		       chunk * sizeof(int32_t));
		size_t pkt_len = offsetof(udp_rf_pkt_t, data) +
		                 chunk * sizeof(int32_t);
		sendto(g_udp_sock, &pkt, pkt_len, 0,
		       (struct sockaddr *)&g_udp_dst, sizeof(g_udp_dst));
		remaining -= chunk;
		pos += chunk;
	}
}

/* ── Frequency sweep globals ──────────────────────────────────────────── */
volatile int      g_mode              = MODE_NORMAL;
volatile int      g_sweep_count       = 10;
volatile int64_t  g_sweep_start_freq  = 3000e6;
volatile int      g_antenna_count     = 4;

volatile int     g_sweep_freq_idx    = 0;
volatile int64_t g_sweep_target_freq = 0;
volatile int     g_freq_confirmed   = 0;

/* antenna-mode specific */
volatile int64_t  g_antenna_freq           = 0;

void udp_sender_close(void)
{
	if (g_udp_sock >= 0) {
		close(g_udp_sock);
		g_udp_sock = -1;
		printf("UDP sender: closed\n");
	}
}

/* ── UDP config receiver ───────────────────────────────────────────────── */
volatile int g_cfg_running = 1;

void udp_send_hw_status(const udp_cfg_pkt_t *status)
{
	if (g_udp_sock < 0) return;

	udp_cfg_pkt_t pkt = *status;
	pkt.magic = UDP_HW_STATUS_MAGIC;   // override magic

	sendto(g_udp_sock, &pkt, sizeof(pkt), 0,
	       (struct sockaddr *)&g_udp_dst, sizeof(g_udp_dst));
}

void *udp_cfg_thread(void *arg)
{
	int sock = socket(AF_INET, SOCK_DGRAM, 0);
	if (sock < 0) {
		printf("UDP cfg: socket create failed\n");
		return NULL;
	}

	struct sockaddr_in addr;
	memset(&addr, 0, sizeof(addr));
	addr.sin_family      = AF_INET;
	addr.sin_port        = htons(UDP_CFG_PORT);
	addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);

	if (bind(sock, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
		printf("UDP cfg: bind port %d failed\n", UDP_CFG_PORT);
		close(sock);
		return NULL;
	}

	struct timeval tv = { .tv_sec = 0, .tv_usec = 300000 };
	setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

	printf("UDP cfg: listening on port %d\n", UDP_CFG_PORT);

	while (g_cfg_running) {
		udp_cfg_pkt_t pkt;
		ssize_t n = recvfrom(sock, &pkt, sizeof(pkt), 0, NULL, NULL);
		if (n < (ssize_t)sizeof(pkt))
			continue;
		if (pkt.magic != UDP_CFG_MAGIC)
			continue;

		printf("UDP cfg: set freq TX=%.3f MHz  RX=%.3f MHz  "
		       "txatt=[%d %d %d %d]  rxgain=[%d %d %d %d]\n",
		       pkt.freq_tx / 1e6, pkt.freq_rx / 1e6,
		       pkt.tx_att[0], pkt.tx_att[1], pkt.tx_att[2], pkt.tx_att[3],
		       pkt.rx_gain[0], pkt.rx_gain[1], pkt.rx_gain[2], pkt.rx_gain[3]);

		/* in antenna mode, accept frequency change from Python */
		if (g_mode == MODE_ANTENNA) {
			g_antenna_freq = pkt.freq_tx;
			g_freq_confirmed = 0;
			setCtrlFreq(pkt.freq_tx, pkt.freq_rx);
			printf("UDP cfg: antenna mode, set freq to %.3f MHz\n",
			       pkt.freq_tx / 1e6);
		} else {
			setCtrlFreq(pkt.freq_tx, pkt.freq_rx);
		}
		{
			int att[4]  = {pkt.tx_att[0], pkt.tx_att[1],
				       pkt.tx_att[2], pkt.tx_att[3]};
			int gain[4] = {pkt.rx_gain[0], pkt.rx_gain[1],
				       pkt.rx_gain[2], pkt.rx_gain[3]};
			setCtrlGainTx(att);
			setCtrlGainRx(gain);
		}
	}

	close(sock);
	printf("UDP cfg: stopped\n");
	return NULL;
}
