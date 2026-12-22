#include "dpdkrf_timestamp.h"
static dpdkrf_epoch_t radio_epoch;
#define _GNU_SOURCE
#include <errno.h>
#include <limits.h>

#include <rte_eal.h>
#include <rte_ethdev.h>
#include <rte_mbuf.h>
#include <rte_malloc.h>
#include <rte_timer.h>
#include<sys/types.h>
#include<sys/stat.h>
#include<fcntl.h>
#include <stdlib.h>
#include<unistd.h>
#include <sched.h>
#include <pthread.h>
#include <string.h> /**> memset */
#include <signal.h>
#include <termios.h>
#include <rte_eal.h> /**> rte_eal_init */
#include <rte_debug.h> /**> for rte_panic */
#include <rte_errno.h> /**> rte_errno global var */
#include <rte_memzone.h> /**> rte_memzone_dump */
#include <rte_memcpy.h>
#include <rte_string_fns.h>
#include <rte_spinlock.h>
#include <time.h>  /** For SLEEP **/
#include <getopt.h>
#include <stdio.h>
#include <arpa/inet.h>
#include <stdbool.h>
#include <inttypes.h>
#include <sys/time.h>
#include <math.h>
#include "dpdkrf_oai.h"
#include "dpdkrf_if.h"
#include "common/utils/LOG/log.h"
#include "common/utils/LOG/vcd_signal_dumper.h"
#define SAMPLE_PER_PACKAGE 960


int num_devices = 0;

static void iq_diagnostics(const char *direction, const int16_t *samples, int nsamps, unsigned long count) {
  if (!getenv("DPDKRF_IQ_DIAGNOSTICS") || (count > 10 && count % 2003 != 0)) return;
  double energy = 0;
  int peak = 0, nonzero = 0, above8191 = 0, near_rail = 0;
  for (int i = 0; i < nsamps * 2; ++i) {
    int v = samples[i];
    energy += (double)v * v;
    if (abs(v) > peak) peak = abs(v);
    nonzero += v != 0;
    above8191 += abs(v) > 8191;
    near_rail += abs(v) >= 32760;
  }
  LOG_I(HW, "DPDKRF_IQ %s call=%lu samples=%d rms=%.3f peak=%d nonzero=%d above8191=%d near_rail=%d\n",
        direction, count, nsamps, sqrt(energy/(nsamps*2)), peak, nonzero, above8191, near_rail);
}


#include "gnb_rx_scale.h"
static unsigned gnb_rx_shift;
static uint64_t gnb_rx_components,gnb_rx_clipped,gnb_rx_calls;
static void gnb_rx_scale_final(void) {
  fprintf(stderr,"OWN_GNB_RX_SCALE_FINAL shift=%u calls=%lu components=%lu clipped=%lu\n",
          gnb_rx_shift,gnb_rx_calls,gnb_rx_components,gnb_rx_clipped);
}
#define DEFAULT_NUM 61440
static uint8_t cache_rx[4][SAMPLE_PER_PACKAGE*512];
static uint8_t cache_tx[4][SAMPLE_PER_PACKAGE*512];
/* Own the scaled TX samples: never change the caller's reusable OAI buffer. */
#define DPDKRF_MAX_SAMPLES 1228800
static uint16_t *scaled_tx[4];
static pthread_mutex_t eal_mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t eal_cond = PTHREAD_COND_INITIALIZER;
static int eal_ready;
static int rx_core, ctrl_core;
static int required_core(const char *name) {
  const char *s = getenv(name);
  char *end;
  AssertFatal(s && *s, "Missing %s\n", name);
  errno = 0;
  long n = strtol(s, &end, 10);
  AssertFatal(!errno && !*end && n >= 0 && n < RTE_MAX_LCORE, "Invalid %s\n", name);
  return n;
}

#define CTRL_BUF_NUM 64
int32_t gTxCtrlBuf[SAMPLE_PER_PACKAGE * 2 * CTRL_BUF_NUM] __attribute__((aligned(8)));
int32_t gRxCtrlBuf[SAMPLE_PER_PACKAGE * 2 * CTRL_BUF_NUM] __attribute__((aligned(8)));

int gRxCtrlIdx = 0;
int gRxCtrlIdxRead = 0;

int g_syncing = -1;

int g_rate = 1;

int32_t test_dpdkrf_read (openair0_device_t *device, openair0_timestamp_t *ptimestamp, void **buff1, int nsamps, int cc){

	void *buff[4];
	for (int i = 0; i < cc; i++)
	{
		buff[i] = buff1[i];
	}

	for (int i = cc; i < 4; i++)
	{
		buff[i] = cache_rx[1];
	}
VCD_SIGNAL_DUMPER_DUMP_FUNCTION_BY_NAME( VCD_SIGNAL_DUMPER_FUNCTIONS_TRX_READ_RF, 1 );
	int32_t rr = trx_dpdkrf_read((uint8_t **)buff, nsamps, (uint64_t *)ptimestamp,cc);
    if (rr > 0) {
      AssertFatal(cc==1 && rr<=nsamps && rr<=DPDKRF_MAX_SAMPLES,"Invalid receive dimensions\n");
      if(gnb_rx_shift)gnb_rx_clipped+=own_gnb_scale_i16((int16_t*)buff1[0],(size_t)rr*2,gnb_rx_shift);
      gnb_rx_components+=(uint64_t)rr*2;gnb_rx_calls++;
      static unsigned long rx_calls;
      iq_diagnostics("RX", buff1[0], rr, ++rx_calls);
      uint64_t relative;
      AssertFatal(dpdkrf_rx_timestamp(&radio_epoch, *ptimestamp, &relative),
                  "DPDKRF hardware timestamp regressed before initial epoch\n");
      *ptimestamp = relative;
    }
VCD_SIGNAL_DUMPER_DUMP_FUNCTION_BY_NAME( VCD_SIGNAL_DUMPER_FUNCTIONS_TRX_READ_RF, 0 );
    return rr;

}

int32_t test_dpdkrf_write (openair0_device_t *device,openair0_timestamp_t timestamp, void **buff1, int nsamps, int cc, int flags){

  AssertFatal(cc > 0 && cc <= 4 && nsamps > 0 && nsamps <= DPDKRF_MAX_SAMPLES,
              "DPDKRF TX dimensions out of range\n");
  static unsigned long input_calls;
  iq_diagnostics("TX_INPUT", buff1[0], nsamps, ++input_calls);
  uint8_t *buff[4];
  for (int i = 0; i < cc; ++i) {
    const int16_t *source = buff1[i];
    unsigned clipped = 0;
    for (int j = 0; j < nsamps * 2; ++j) {
      int32_t value = (int32_t)source[j] * 16;
      if (value > INT16_MAX) { value = INT16_MAX; clipped++; }
      if (value < INT16_MIN) { value = INT16_MIN; clipped++; }
      scaled_tx[i][j] = (uint16_t)(int16_t)value;
    }
    static unsigned reports;
    if (clipped && reports++ < 8) LOG_W(HW, "DPDKRF_TX_SCALE clipped=%u samples=%d\n", clipped, nsamps*2);
    buff[i] = (uint8_t *)scaled_tx[i];
  }
  for (int i = cc; i < 4; ++i) buff[i] = cache_tx[i];
  static unsigned long tx_calls;
  iq_diagnostics("TX", (const int16_t *)scaled_tx[0], nsamps, ++tx_calls);
  uint64_t hardware_timestamp;
  AssertFatal(dpdkrf_tx_timestamp(&radio_epoch, timestamp, &hardware_timestamp),
              "DPDKRF TX before RX epoch initialization or timestamp overflow\n");
  return trx_dpdkrf_write(buff, nsamps, hardware_timestamp, cc);
}

int trx_dpdkrf_set_trig(openair0_device_t* device, int en, int period, int len, int offset, int enTig, int mode) {
    printf("trig en %d, period %d, len %d, offset %d, enTig %d, mode %d\n", en, period, len, offset, enTig, mode);
    trx_dpdkrf_setTrigPara(en, period, len, offset, enTig, mode);

    return(0);
}

int trx_dpdkrf_start(openair0_device_t *device) {
    openair0_config_t *openair0_cfg;
	//uint8_t **txpCtrlgain = rte_malloc(NULL, 4 * sizeof(uint8_t), 0);
	//for (int i = 0; i < 4; i++)
	//{
	//	txpCtrlgain[i] = (uint8_t *)gTxCtrlBuf;
	//}
	LOG_I(HW, "[dpdkrf] Start dpdkrf ...\n");
    sleep(2);
    openair0_cfg = device->openair0_cfg;
#if 1
	dpdk_device_start(rx_core, ctrl_core, 5000, openair0_cfg->tx_num_channels, openair0_cfg->rx_num_channels, g_rate, 0);  // 0: nothing 1: auto adjust loopback delay; 2: gps in; 4: trig in; 6：gps&trig auto
    //printf("tx txbase %p, txbase[0] %p, &txbase[0][0] %p,  rx addr %p ,rxbase[0] %p, &rxbase[0][0] %p\n",
    //openair0_cfg->txbase,
    //openair0_cfg->txbase[0],
   // &openair0_cfg->txbase[0][0],
   // openair0_cfg->rxbase,
   // openair0_cfg->rxbase[0],
   // &openair0_cfg->rxbase[0][0]);

    sleep(1);
    //printf("trx_dpdkrf_start FREQ NOT SET!!!!!!!\n\n\n\n\n\n\n\n\n\n\n\n");
	//trx_dpdkrf_getInfo(0);
    //sleep(1);

    trx_dpdkrf_setFreq((int64_t)openair0_cfg->rx_freq[0], (int64_t)openair0_cfg->tx_freq[0], 0);
    printf("set freq = %ld %ld\n\n",(int64_t)(openair0_cfg->rx_freq[0]), (int64_t)(openair0_cfg->tx_freq[0]));
    //sleep(1);

    //int64_t txgetfreq, rxgetfreq;
    //int ret = trx_dpdkrf_getFreq( &rxgetfreq, &txgetfreq, 0);
    //printf("get freq = rx %ld tx: %ld\n\n",rxgetfreq, txgetfreq);
    //usleep(500);

    int rxgain[8];
	rxgain[0] = openair0_cfg->rx_gain[0];
     int txgain[8];
	txgain[0] = openair0_cfg->tx_gain[0];

	trx_dpdkrf_gainTx(txgain, 0x01);
	//sleep(1);
	trx_dpdkrf_gainRx(rxgain, 0x01);
	printf("txgains (0-30) %d, rxgains(30-0) %d\n", (int)(openair0_cfg->tx_gain[0]), (int)(openair0_cfg->rx_gain[0]));

    //trx_dpdkrf_set_trig(device, 0, 0, 0, 0, 0, 0);
    //trx_dpdkrf_set_osc(device, 1);
    //trx_dpdkrf_set_osc(device, -1);
    //trx_dpdkrf_set_osc(device,-1);
    //trx_dpdkrf_set_osc(device,-1);
    //trx_dpdkrf_set_osc(device,-1);
    //trx_dpdkrf_set_osc(device,-1);
#endif
	return 0;
}

void trx_dpdkrf_end(openair0_device_t *device){
}
int trx_dpdkrf_get_stats(openair0_device_t* device) {
    return(0);
}
int trx_dpdkrf_reset_stats(openair0_device_t* device) {
    return(0);
}
int trx_dpdkrf_stop(openair0_device_t* device) {
    return(0);
}
int trx_dpdkrf_set_freq(openair0_device_t* device, openair0_config_t *openair0_cfg) {
    printf("trx_dpdkrf_set_freq \n");
    printf("1freq = %ld %ld\n\n",(int64_t)(openair0_cfg->rx_freq[0]), (int64_t)(openair0_cfg->tx_freq[0]));
    // uint8_t **txpCtrl = rte_malloc(NULL, 4 * sizeof(uint8_t), 0);
    // trx_setMsgFreq(gTxCtrlBuf, (uint64_t)(openair0_cfg->rx_freq[0]),(uint64_t)(openair0_cfg->tx_freq[0]));
	// txpCtrl[0] = (uint8_t *)gTxCtrlBuf;
	// trx_dpdkrf_write_ctrl(txpCtrl);
    printf("trx_dpdkrf_set_freq FREQ NOT SET!!!!!!!\n\n\n\n\n\n\n\n\n\n\n\n");
    //trx_dpdkrf_setFreq(openair0_cfg->rx_freq[0], openair0_cfg->tx_freq[0]);

    trx_dpdkrf_setFreq((int64_t)openair0_cfg->rx_freq[0], (int64_t)openair0_cfg->tx_freq[0], 0);


    return(0);
}

int trx_dpdkrf_set_osc(openair0_device_t* device, int iqShiftVal) {
    printf("adjust osc %d\n", iqShiftVal);
    int val = 1;
    if (iqShiftVal < 0)
       val = -1;
    trx_dpdkrf_setOsc(val, 0);

    return(0);
}


int trx_dpdkrf_set_gains(openair0_device_t* device, openair0_config_t *openair0_cfg) {

   #if 0
   if (openair0_cfg->rx_gain[0] > 65+openair0_cfg->rx_gain_offset[0]) {
        LOG_E(HW, "[oxgrf] Reduce RX Gain 0 by %f dB\n", openair0_cfg->rx_gain[0] - openair0_cfg->rx_gain_offset[0] - 65);
    return -1;
    }

    uint8_t **txpCtrl = rte_malloc(NULL, 4 * sizeof(uint8_t), 0);
    trx_setMsgGainRx(gTxCtrlBuf,(uint32_t)(openair0_cfg->rx_gain[0] > 65?65:openair0_cfg->rx_gain[0]),(uint32_t)(openair0_cfg->rx_gain[1] > 65?65:openair0_cfg->rx_gain[1]),100,100 );
    int tx_gain1 = ((uint32_t)openair0_cfg->tx_gain[0] > 90?90:(uint32_t)openair0_cfg->tx_gain[0]);
    int tx_gain2 = ((uint32_t)openair0_cfg->tx_gain[1] > 90?90:(uint32_t)openair0_cfg->tx_gain[1]);
    trx_setMsgGainTx(gTxCtrlBuf, (90 - tx_gain1) * 1000,(90 - tx_gain2) * 1000,100,100);
	txpCtrl[0] = (uint8_t *)gTxCtrlBuf;
	trx_dpdkrf_write_ctrl(txpCtrl);
    #endif
    printf("trx_dpdkrf_set_gains GAIN NOT SET!!!!!!!\n\n\n\n\n\n\n\n\n\n\n\n");
	//trx_dpdkrf_gainTx(openair0_cfg->tx_gain[0], openair0_cfg->tx_gain[0], openair0_cfg->tx_gain[0], openair0_cfg->tx_gain[0]);
	sleep(1);
	//trx_dpdkrf_gainTx(openair0_cfg->rx_gain[0], openair0_cfg->rx_gain[0], openair0_cfg->rx_gain[0], openair0_cfg->rx_gain[0]);
	printf("txgains (0-30) %d, rxgains(30-0) %d\n", (int)(openair0_cfg->tx_gain[0]), (int)(openair0_cfg->rx_gain[0]));

    return(0);
}


void *dpdk_init(void *arg) {
  /* Busy-poll workers must not inherit the OAI RU thread's FIFO priority. */
  struct sched_param normal = {.sched_priority = 0};
  AssertFatal(pthread_setschedparam(pthread_self(), SCHED_OTHER, &normal) == 0,
              "Cannot set DPDK EAL to normal scheduling\n");
  const char *args = getenv("DPDKRF_EAL_ARGS");
  AssertFatal(args && *args, "DPDKRF_EAL_ARGS must explicitly select CPU cores and data PCI devices\n");
  char *copy = strdup(args), *save = NULL;
  char *argv[32] = {"oai-dpdkrf"};
  int argc = 1;
  for (char *s = strtok_r(copy, " \t", &save); s; s = strtok_r(NULL, " \t", &save)) {
    AssertFatal(argc < 31, "Too many DPDKRF EAL arguments\n");
    argv[argc++] = s;
  }
  AssertFatal(rte_eal_init(argc, argv) >= 0, "DPDKRF EAL initialization failed\n");
  AssertFatal(rte_lcore_is_enabled(rx_core) && rte_lcore_is_enabled(ctrl_core)
              && rx_core != ctrl_core && rx_core != rte_get_main_lcore()
              && ctrl_core != rte_get_main_lcore(), "DPDKRF worker core mapping invalid\n");
  AssertFatal(rte_eth_dev_count_avail() > 0, "No DPDK RF data port\n");
  pthread_mutex_lock(&eal_mutex);
  eal_ready = 1;
  pthread_cond_signal(&eal_cond);
  pthread_mutex_unlock(&eal_mutex);
  /* Keep EAL's main thread alive; process lifetime owns this vendor backend. */
  for (;;) sleep(100);
  return NULL;
}

int device_init(openair0_device_t *device, openair0_config_t *openair0_cfg) {
    const char *shift_string=getenv("DPDKRF_GNB_RX_SHIFT");
    char *shift_end=NULL;
    long shift=shift_string?strtol(shift_string,&shift_end,10):0;
    AssertFatal(shift_string && *shift_string && !*shift_end && shift>=0 && shift<=4,
                "Explicit DPDKRF_GNB_RX_SHIFT0..4 required for candidate\n");
    gnb_rx_shift=(unsigned)shift;
    AssertFatal(atexit(gnb_rx_scale_final)==0,"Cannot register receive scale report\n");
    fprintf(stderr,"OWN_GNB_RX_SCALE_INIT shift=%u multiplier=%u tx_unchanged=1\n",gnb_rx_shift,1U<<gnb_rx_shift);


    dpdkrf_state_t *dpdkrf = (dpdkrf_state_t*)malloc(sizeof(dpdkrf_state_t));
    memset(dpdkrf, 0, sizeof(dpdkrf_state_t));

    LOG_I(HW, "[dpdkrf] openair0_cfg[0].sdr_addrs == '%s'\n", openair0_cfg[0].sdr_addrs);
    LOG_I(HW, "[dpdkrf] openair0_cfg[0].rx_num_channels == '%d'\n", openair0_cfg[0].rx_num_channels);
    LOG_I(HW, "[dpdkrf] openair0_cfg[0].tx_num_channels == '%d'\n", openair0_cfg[0].tx_num_channels);
    // init required params
    switch ((int)openair0_cfg->sample_rate) {
    case 122880000:
        openair0_cfg->samples_per_packet    = 122880;
        openair0_cfg->tx_sample_advance     = 0;//1232;
        openair0_cfg[0].tx_bw               = 100e6;
        openair0_cfg[0].rx_bw               = 100e6;
        g_rate = 1;
        break;
    case 61440000:
        openair0_cfg->samples_per_packet    = 61440;
        openair0_cfg->tx_sample_advance     = 0;
        openair0_cfg[0].tx_bw               = 40e6;
        openair0_cfg[0].rx_bw               = 40e6;
        g_rate = 2;
        break;
    case 30720000:
        openair0_cfg->samples_per_packet    = 30720;
        openair0_cfg->tx_sample_advance     = 0;
        openair0_cfg[0].tx_bw               = 20e6;
        openair0_cfg[0].rx_bw               = 20e6;
        g_rate =  4;
        break;
    case 15360000:
        openair0_cfg->samples_per_packet    = 15360;
        openair0_cfg->tx_sample_advance     = 0;
        openair0_cfg[0].tx_bw               = 10e6;
        openair0_cfg[0].rx_bw               = 10e6;
        g_rate = 8;
        break;
    case 7680000:
        openair0_cfg->samples_per_packet    = 7680;
        openair0_cfg->tx_sample_advance     = 0;
        openair0_cfg[0].tx_bw               = 5e6;
        openair0_cfg[0].rx_bw               = 5e6;
        break;
    case 1920000:
        openair0_cfg->samples_per_packet    = 1920;
        openair0_cfg->tx_sample_advance     = 0;
        openair0_cfg[0].tx_bw               = 1.25e6;
        openair0_cfg[0].rx_bw               = 1.25e6;
        break;
    default:
        LOG_I(HW, "[dpdkrf] Error: unknown sampling rate %f\n", openair0_cfg->sample_rate);
        free(dpdkrf);
        exit(-1);
        break;
    }


    dpdkrf->sample_rate = (unsigned int)openair0_cfg->sample_rate;
    LOG_I(HW, "[rf] sampling_rate %d\n", dpdkrf->sample_rate);
    dpdkrf->rx_num_channels = openair0_cfg[0].rx_num_channels;
    dpdkrf->tx_num_channels = openair0_cfg[0].tx_num_channels;


	for (int i = 0; i < 1920 * 2; i++)
		gTxCtrlBuf[i] = i;


    AssertFatal(openair0_cfg->rx_num_channels == 1 && openair0_cfg->tx_num_channels == 1,
                "Initial DPDKRF migration supports verified SISO only\n");
    rx_core = required_core("DPDKRF_RX_CORE");
    ctrl_core = required_core("DPDKRF_CTRL_CORE");
    for (int i = 0; i < openair0_cfg->tx_num_channels; ++i)
      AssertFatal(posix_memalign((void **)&scaled_tx[i], 64, DPDKRF_MAX_SAMPLES * 4) == 0,
                  "Cannot allocate DPDKRF TX scratch buffer\n");
    pthread_t thread_id;
    int ret;

    ret = pthread_create(&thread_id, NULL, dpdk_init, NULL);
    if (ret!= 0) {
        fprintf(stderr, "Error creating thread dpdk_init.\n");
        return 1;
    }
    ret = rte_thread_setname(thread_id,"dpdkrf-eal");

    pthread_mutex_lock(&eal_mutex);
    while (!eal_ready) pthread_cond_wait(&eal_cond, &eal_mutex);
    pthread_mutex_unlock(&eal_mutex);
    pthread_detach(thread_id);
    //device->Mod_id               = num_devices++;
    device->type                 = DPDKRF_DEV;
    device->trx_start_func       = trx_dpdkrf_start;
    device->trx_end_func         = trx_dpdkrf_end;
    device->trx_read_func        = test_dpdkrf_read;
    device->trx_write_func       = test_dpdkrf_write;
    device->trx_get_stats_func   = trx_dpdkrf_get_stats;
    device->trx_reset_stats_func = trx_dpdkrf_reset_stats;
    device->trx_stop_func        = trx_dpdkrf_stop;
    device->trx_set_freq_func    = trx_dpdkrf_set_freq;
    device->trx_set_gains_func   = trx_dpdkrf_set_gains;


    device->openair0_cfg         = openair0_cfg;
    device->priv                 = (void *)dpdkrf;

#if 0
	Dpdk_device_init(14, 15, 2, 2 , 50000, 1);
	sleep(1);
	trx_dpdkrf_setFreq(openair0_cfg->rx_freq[0], openair0_cfg->tx_freq[0]);
    //trx_dpdkrf_setFreq(3349380000, 3349380000);
	sleep(1);
    trx_dpdkrf_gainTx(openair0_cfg->tx_gain[0], openair0_cfg->tx_gain[0], openair0_cfg->tx_gain[0], openair0_cfg->tx_gain[0]);
	sleep(1);
	trx_dpdkrf_gainTx(openair0_cfg->rx_gain[0], openair0_cfg->rx_gain[0], openair0_cfg->rx_gain[0], openair0_cfg->rx_gain[0]);
	printf("txgains (0-30) %d, rxgains(30-0) %d\n", (int)(openair0_cfg->tx_gain[0]), (int)(openair0_cfg->rx_gain[0]));

#endif
    // rte_timer_setup();
    return 0;
}
