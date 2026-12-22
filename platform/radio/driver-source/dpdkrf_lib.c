#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "vendor_rf_tx_generation.h"

#define _GNU_SOURCE

#include <rte_ethdev.h>

#include "dpdkrf_lib.h"
#include "vendor_rf_siso_copy.h"
#include "vendor_rf_rx_mbuf_reuse.h"
#include "vendor_rf_quiet_hotpath.h"
#include "vendor_rf_poll_burst.h"

#define PHY_PACKEGE_HEADER_LEN 64

#define FRAME_TYPE_MASK 0xffff000000000000
#define FRAME_TYPE_DATA 0x11111111
#define FRAME_TYPE_CTRL 0x22222222
#define DATA_SEQ_NUM_MASK 0xffffffffffff

struct ST_DEV_CFG
{
	int enable;

	int nPackPerFrame;

	int32_t *rxBuf[8];
	int32_t *txBuf[8];

	struct rte_mempool *tx_mp;
	struct rte_mempool *rx_mp;
};

struct ST_DEV_CFG gDevCfg[2];
int64_t lastFrameIdxRx[2] __attribute__((aligned(64))) = {-2, -2};   /* 最近收到的超包号(rxSeqN>>3), 供上层取样本位置 */
int64_t lastFrameIdxTx[2] __attribute__((aligned(64))) = {-2, -2};
int64_t lastSeqRx[2] __attribute__((aligned(64))) = {-2, -2};        /* 最近收到的原始SN(每包+1), 用于连续性/丢包校验 */
static uint64_t packageHead[8] = {0x1100ffeeddccbbaa,
								  0x2000450008554422,
								  0x971140004000001c,
								  0xc06601a8c00a0110,
								  0x108202e16d204,
								  0,
								  0x00000102,
								  0xaaaaaaaa11111111};
static struct rte_mbuf *dpdk_dataPack(struct ST_DEV_CFG *host, int32_t **buf, int ctrlFlag, uint64_t seqN, struct rte_mbuf *reuse)
{
	struct rte_mbuf *mbuf = reuse ? reuse : rte_pktmbuf_alloc(host->tx_mp);
    if (reuse) rte_pktmbuf_reset(mbuf); /* Clear RX/offload metadata; preserve RX pool ownership. */
	if (!mbuf)
	{
		rte_exit(EXIT_FAILURE, "rte_pktmbuf_alloc 364\n");
	}

	mbuf->pkt_len = SAMPLE_PER_PACKAGE * 4 + PHY_PACKEGE_HEADER_LEN;
	mbuf->data_len = mbuf->pkt_len;

	uint8_t *pktdata = rte_pktmbuf_mtod(mbuf, uint8_t *);
	rte_memcpy(pktdata, packageHead, 64);

	uint32_t *pCtrl = (uint32_t *)(pktdata + 56);
	uint64_t *pSn = (uint64_t *)(pktdata + 40);
	uint32_t *pAntIdx = (uint32_t *)(pktdata + 36);
	uint8_t *pData = pktdata + 64;

	int ant = (seqN & 7);
	*pSn = seqN;
	*pAntIdx = ((ant + 1) << 16) | 0x0820;
	if (ctrlFlag == 0)
	{
		*pCtrl = FRAME_TYPE_DATA;
        if ((dpdkrf_gnb_copy_mode_get() & DPDKRF_GNB_COPY_TX_ZERO) && ant!=0)
            memset(pData,0,SAMPLE_PER_PACKAGE * 4); /* Every reused mbuf explicitly zeroed. */
        else
		rte_memcpy(pData, buf[0], SAMPLE_PER_PACKAGE * 4);
	}
	else
	{
		*pCtrl = FRAME_TYPE_CTRL;
        /* Control messages are smaller than an IQ packet; never read beyond
         * the message into later queue entries or unrelated process memory. */
        extern unsigned dpdk_control_message_size(void);
        unsigned control_size = dpdk_control_message_size();
        if (control_size > SAMPLE_PER_PACKAGE * 4) rte_exit(EXIT_FAILURE, "Control message too large\n");
        memset(pData, 0, SAMPLE_PER_PACKAGE * 4);
        rte_memcpy(pData, buf[0], control_size);
        if (getenv("DPDKRF_PACKET_DIAGNOSTICS")) {
            extern void dpdk_debug_tx_control(const void *);
            dpdk_debug_tx_control(pData);
        }

		// printf("sned ctrl frame %x, %x\r\n", *buf[0], *(buf[0] + 1));
	}
	return mbuf;
}

#define BURST_SIZE 640
#define RXTX_SIZE 64
int dpdk_mainloop(__attribute__((unused)) void *arg)
{
    struct dpdkrf_poll_diag poll_diag;
    const unsigned rx_burst_limit=dpdkrf_poll_configure(&poll_diag);
    const int control_only = getenv("DPDKRF_CONTROL_ONLY") != NULL;
    const int reuse_rx_mbuf = dpdkrf_rx_reuse_configure();
    int reuse_first_reported = 0; /* Sole poll producer; no cross-thread sharing. */
    unsigned packet_lead = 64;
    const char *lead_env = getenv("DPDKRF_PACKET_LEAD");
    if (lead_env) {
        char *end;
        unsigned long n = strtoul(lead_env, &end, 10);
        if (!*lead_env || *end || n < 64 || n > 1024 || n % 8)
            rte_exit(EXIT_FAILURE, "Invalid DPDKRF_PACKET_LEAD\n");
        packet_lead = n;
    }
    printf("DPDKRF packet lead = %u (%g us)\n", packet_lead, packet_lead/8.0*2048/122.88);

	int *pp = arg;
	usleep(*pp);

	printf("libdpdkrf: make date is %s\r\n", __DATE__);

	struct rte_mbuf *rx_1[BURST_SIZE];
	struct rte_mbuf *tx_1[BURST_SIZE];
	int rx_rc_1 = rte_mempool_get_bulk(gDevCfg[0].rx_mp, (void **)rx_1, BURST_SIZE);

	int cntErrClean = 0;
	int cntErr = 40;
	int logBuf[8] = {0, 0, 0, 0, 0, 0, 0, 0};
	int rxCleanDelay = 20000;

	while (1)
	{
		for (int sockIdx = 0; sockIdx < 1; sockIdx++)
		{
			struct ST_DEV_CFG *host = &gDevCfg[sockIdx];

			if ((host->enable) == 0)
				continue;

			struct rte_mbuf **rxp;
			struct rte_mbuf **txp;
			rxp = rx_1;
			txp = tx_1;

			int num_recvd = rte_eth_rx_burst(sockIdx, 0, rxp, rx_burst_limit);

			if (num_recvd > 0)
			{
                dpdkrf_poll_begin(&poll_diag,(unsigned)num_recvd);
				cntErrClean += num_recvd;
				if (cntErrClean > 20000)
				{
					cntErrClean = 0;
					cntErr = 0;
				}

				logBuf[sockIdx*4] += num_recvd;
				if (num_recvd > logBuf[sockIdx*4+1])
					logBuf[sockIdx*4+1] = num_recvd;

				void *txCtrlAddr = NULL;
				int32_t *pBufTx[2];
				int num_tx = 0;
				for (int i = 0; i < num_recvd; i++)
				{
                    int rx_queued_for_tx = 0;
					if (0) //(cntErr++) < 10)
					{
						uint64_t *pIp = (uint64_t *)rte_pktmbuf_mtod_offset(rxp[i], long long *, 0);
						printf("debug: IP= %08lx, %08lx,%08lx,%08lx; %08lx, %08lx,%08lx, %08lx;\r\n", pIp[0], pIp[1], pIp[2], pIp[3], pIp[4], pIp[5], pIp[6], pIp[7]);
						uint8_t *pktdata = rte_pktmbuf_mtod(rxp[i], uint8_t *);
						uint32_t *pCtrl = (uint32_t *)(pktdata + 56);
						uint64_t *pSn = (uint64_t *)(pktdata + 40);
						uint32_t *pAntIdx = (uint32_t *)(pktdata + 36);
						printf("debug: ddd= %04x, %08lx,%04x,\r\n", *pCtrl, *pSn, *pAntIdx);
					}

					uint64_t *pBase = (uint64_t *)rte_pktmbuf_mtod_offset(rxp[i], long long *, 0);
					uint8_t *pData = rte_pktmbuf_mtod(rxp[i], uint8_t *);
					// uint32_t pAntIdx = *((uint32_t *)(pData + 36));
					pData += 64;

					uint32_t frameType = pBase[7] & 0xffffffff;
                    if (getenv("DPDKRF_PACKET_DIAGNOSTICS")) {
                        static unsigned diag_bad,diag_ctrl;
                        if ((frameType == FRAME_TYPE_CTRL && diag_ctrl++ < 12) ||
                            (frameType != FRAME_TYPE_DATA && frameType != FRAME_TYPE_CTRL && diag_bad++ < 12)) {
                            printf("RX_PACKET_META type=%x len=%u data_len=%u segments=%u flags=%lx head=%lx,%lx,%lx,%lx,%lx,%lx,%lx,%lx\n",
                                   frameType,rxp[i]->pkt_len,rxp[i]->data_len,rxp[i]->nb_segs,rxp[i]->ol_flags,
                                   pBase[0],pBase[1],pBase[2],pBase[3],pBase[4],pBase[5],pBase[6],pBase[7]);
                        }
                    }

					uint64_t rxSeqN = pBase[5];

					logBuf[sockIdx*4+3] = rxSeqN;

					if (frameType == FRAME_TYPE_DATA)
					{
						int ant = rxSeqN & 7;
						int nn = ((rxSeqN >> 3) % (host->nPackPerFrame)) * SAMPLE_PER_PACKAGE;
						if (!(dpdkrf_gnb_copy_mode_get() & DPDKRF_GNB_COPY_RX_SKIP) || ant==0)
						rte_memcpy((host->rxBuf[ant]) + nn, pData, SAMPLE_PER_PACKAGE * 4);

						if ((lastSeqRx[sockIdx] != -1) && (rxSeqN != ((lastSeqRx[sockIdx] + 1) & DATA_SEQ_NUM_MASK)))
						{
							if (dpdkrf_hot_error_allow(DPDKRF_HOT_RX_SN,(cntErr++) < 40,0))
								printf("dpdklib: rx SN error %d: sock=%d, last=%ld, cur=%ld; \r\n", cntErr, sockIdx, lastSeqRx[sockIdx], rxSeqN);
						}
						lastSeqRx[sockIdx] = rxSeqN;

						if (sockIdx == 0)
						{
							if (rxCleanDelay > 0)
								rxCleanDelay--;
							else
								dpdk_callBack_slot_notify(rxSeqN, logBuf);
						}

						uint64_t txSeqN = rxSeqN + packet_lead;
						nn = ((txSeqN >> 3) % (host->nPackPerFrame)) * SAMPLE_PER_PACKAGE;

						pBufTx[0] = (host->txBuf[txSeqN & 7]) + nn;

                        if (!control_only) {
                            /* RX ring copy and all packet metadata reads above are complete. */
                            struct rte_mbuf *candidate = reuse_rx_mbuf &&
                                dpdkrf_rx_reuse_eligible(rxp[i], host->rx_mp) ? rxp[i] : NULL;
                            if (reuse_rx_mbuf && !reuse_first_reported)
                                dpdkrf_rx_reuse_report_first(&reuse_first_reported,rxp[i],host->rx_mp,candidate != NULL);
                            if (dpdkrf_gen_enabled && (txSeqN&7)==0) {
                                uint64_t tags[DPDKRF_GEN_PROBES];
                                const uint64_t sample=(txSeqN>>3)*SAMPLE_PER_PACKAGE;
                                dpdkrf_gen_snapshot(sample,tags);
                                txp[num_tx]=dpdk_dataPack(host,pBufTx,0,txSeqN,candidate);
                                dpdkrf_gen_observe(sample,tags);
                            } else txp[num_tx]=dpdk_dataPack(host,pBufTx,0,txSeqN,candidate);
                            rx_queued_for_tx = candidate != NULL;
                        }
						

						if(ant == 7)
						{
							lastFrameIdxRx[sockIdx] = rxSeqN >> 3;
							lastFrameIdxTx[sockIdx] = (txSeqN >> 3) +1;
						}

						if (!control_only) num_tx++;
					}
					else if (frameType == FRAME_TYPE_CTRL)
					{
						dpdk_callback_update_ctrl_by_hw((void *)pData);
					}
					else
					{
						if (dpdkrf_hot_error_allow(DPDKRF_HOT_RX_FRAME_TYPE,cntErr++ < 40,0))
						{
							printf("dpdklib: rx frame type error: sock=%d; ctrlWord=%x,data=%lx, %lx; sn=%lx; last=%lx;\r\n", 
								sockIdx, frameType,pBase[0],pBase[1],pBase[5], lastFrameIdxRx[sockIdx]);
						}
					}

                    /* Reused DATA ownership is now in txp: unsent tail frees it,
                     * or accepted TX completion returns it to its original RX pool. */
					if (!rx_queued_for_tx) rte_pktmbuf_free(rxp[i]);

					if (sockIdx == 0)
					{
						if (txCtrlAddr == NULL)
							txCtrlAddr = dpdk_callback_check_ctrl(rxSeqN);
					}
				}

				if (txCtrlAddr != NULL)
				{
					pBufTx[0] = txCtrlAddr;
					pBufTx[1] = txCtrlAddr;
					txp[num_tx] = dpdk_dataPack(host, pBufTx, 1, 0, NULL);
					num_tx++;
				}

				if (num_tx > 0)
				{
					int k = rte_eth_tx_burst(sockIdx, 0, txp, num_tx);
					if (k < num_tx)
					{
						for (int i = k; i < num_tx; i++)
							rte_pktmbuf_free(txp[i]);

						if (dpdkrf_hot_error_allow(DPDKRF_HOT_TX_BURST_SHORT,(cntErr++) < 40,(uint64_t)(num_tx-k)))
							printf("dpdklib: tx error %d: sock=%d; get %d, but send only %d, drop %d package;\r\n", cntErr, sockIdx, num_recvd, k, num_recvd - k);
					}
				}
                dpdkrf_poll_end(&poll_diag);
			}
			else
			{
				logBuf[sockIdx*4+2] ++;
			}
		}
	}
}

///////////////////////////////////////////////////////////////////////////////////////////////////////////
static const struct rte_eth_conf port_conf_default = {
	.rxmode = {
		.mq_mode = ETH_MQ_RX_RSS,
		.max_rx_pkt_len = 9600,
		.split_hdr_size = 0,
		.offloads = DEV_RX_OFFLOAD_JUMBO_FRAME,
	},
	.rx_adv_conf = {
		.rss_conf = {
			.rss_key = NULL,
			.rss_hf = ETH_RSS_IP | ETH_RSS_TCP | ETH_RSS_UDP | ETH_RSS_SCTP | ETH_RSS_L2_PAYLOAD,
		},
	},
	.txmode = {
		.mq_mode = ETH_MQ_TX_NONE,
		.offloads = (DEV_TX_OFFLOAD_IPV4_CKSUM | DEV_TX_OFFLOAD_MULTI_SEGS),
	},
	.intr_conf = {
		.lsc = 0,
	},
};
static int dpdk_init_device(int portNum)
{
	int ret = 0;

	uint16_t nb_sys_ports = rte_eth_dev_count_avail(); //
	if (nb_sys_ports < portNum)
	{
		rte_exit(EXIT_FAILURE, "No Supported eth found\n");
	}
	for (int idx = 0; idx < portNum; idx++)
	{
		struct ST_DEV_CFG *host = &gDevCfg[idx];

		char name[RTE_MEMZONE_NAMESIZE];
		snprintf(name, sizeof(name), "m-pool-rx:%d", idx);
		host->rx_mp = rte_pktmbuf_pool_create(name, 40960, 512, 0, 9746 + 128, 0);
		if (host->rx_mp == NULL)
		{
			rte_exit(EXIT_FAILURE, " rte_pktmbuf_pool_create failed");
		}

		snprintf(name, sizeof(name), "m-pool-tx:%d", idx);
		host->tx_mp = rte_pktmbuf_pool_create(name, 40960, 512, 0, 9746 + 128, 0);
		if (host->tx_mp == NULL)
		{
			rte_exit(EXIT_FAILURE, " rte_pktmbuf_pool_create failed");
		}

		struct rte_eth_dev_info dev_info;
		rte_eth_dev_info_get(idx, &dev_info); //

		struct rte_eth_conf port_conf = port_conf_default;

		port_conf.rx_adv_conf.rss_conf.rss_hf = 0;
		port_conf.rx_adv_conf.rss_conf.rss_key = NULL;
		port_conf.rxmode.mq_mode = ETH_MQ_RX_NONE;

		if ((ret = rte_eth_dev_configure(idx, 1, 1, &port_conf)) < 0)
		{
			rte_exit(EXIT_FAILURE, "pktgen_mbuf_pool_create : failed\n");
		}

		struct rte_eth_dev *dev = &rte_eth_devices[idx];
		struct rte_eth_conf *conf = &dev->data->dev_conf;
        if (dpdkrf_rx_reuse_requested() && (conf->txmode.offloads & DEV_TX_OFFLOAD_MBUF_FAST_FREE))
            rte_exit(EXIT_FAILURE, "RX mbuf reuse requires mixed-pool-safe TX freeing\n");

		struct rte_eth_rxconf rxq_conf;
		rxq_conf = dev_info.default_rxconf;
		// rxq_conf.offloads = conf->rxmode.offloads;
		rte_eth_rx_queue_setup(idx, 0, 4096, rte_eth_dev_socket_id(idx), &rxq_conf, host->rx_mp);

		struct rte_eth_txconf txconf;
		txconf = dev_info.default_txconf;
		txconf.offloads = conf->txmode.offloads;
		rte_eth_tx_queue_setup(idx, 0, 4096, rte_eth_dev_socket_id(idx), &txconf);

		rte_eth_promiscuous_enable(idx);

		if (rte_eth_dev_start(idx) < 0)
		{
			rte_exit(EXIT_FAILURE, "Could not start\n");
		}
	}
	return nb_sys_ports;
}

void Dpdk_device_init(int32_t **tx_buff, int32_t **rx_buff, int bufPackNum, int dpdkLoopCoreId, int startDelay)
{

	memset(gDevCfg, 0, sizeof(gDevCfg));

	memcpy(gDevCfg[0].txBuf, tx_buff, sizeof(gDevCfg[0].txBuf));
	memcpy(gDevCfg[0].rxBuf, rx_buff, sizeof(gDevCfg[0].rxBuf));

	gDevCfg[0].nPackPerFrame = bufPackNum;
	gDevCfg[0].enable = 1;
	gDevCfg[1].enable = 0;

	dpdk_init_device(1);

	rte_eal_remote_launch(dpdk_mainloop, &startDelay, dpdkLoopCoreId);
}
