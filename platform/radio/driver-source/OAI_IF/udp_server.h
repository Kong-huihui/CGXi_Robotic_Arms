#ifndef UDP_SERVER_H
#define UDP_SERVER_H

#include <stdint.h>
#include <unistd.h>

/* ── UDP data sender (RF IQ → Python) ─────────────────────────────────── */
#define UDP_DST_IP        "127.0.0.1"
#define UDP_DST_PORT      9999
#define UDP_SAMPS_PER_PKT 2048
#define UDP_SEND_NSAMP    2048    // send first N samples of the slot

typedef struct {
	uint32_t magic;       // 0x52464441 "RFDA"
	uint32_t freq_idx;    // frequency index (sweep step or 0 for antenna mode)
	uint32_t ant_idx;     // antenna index 0..3
	uint32_t seq;
	uint32_t nsamp;
	uint64_t timestamp;
	int64_t  freq_hz;     // absolute frequency in Hz
	int32_t data[UDP_SAMPS_PER_PKT];
} __attribute__((packed)) udp_rf_pkt_t;

int  udp_sender_init(void);
void udp_send_slot_data(int slot, uint64_t rxts, int freq_idx, int ant_idx, int64_t freq_hz);
void udp_sender_close(void);

/* ── Frequency sweep state (shared with drv_if.c) ──────────────────────── */
#define SWEEP_COUNT_MAX   20
#define SWEEP_STEP_HZ     100000000LL   // 100 MHz
#define SWEEP_DURATION_TS 10000         // 5s = 10000 * 0.5ms

/* ── Operating mode ─────────────────────────────────────────────────────── */
enum {
	MODE_NORMAL  = 0,   // regular TRX, no IQ data to Python
	MODE_SWEEP   = 1,   // frequency sweep: cycle through N freqs, send IQ
	MODE_ANTENNA = 2,   // antenna mode: fixed freq, multi-antenna IQ, send IQ
};

extern volatile int      g_mode;              // MODE_NORMAL / MODE_SWEEP / MODE_ANTENNA
extern volatile int      g_sweep_count;       // 10 or 20
extern volatile int64_t  g_sweep_start_freq;  // start freq for sweep (Hz)
extern volatile int      g_antenna_count;     // number of antennas in antenna mode

extern volatile int      g_sweep_freq_idx;    // 0..sweep_count-1
extern volatile int64_t  g_sweep_target_freq; // current target freq (Hz)
extern volatile int      g_freq_confirmed;   // 1 when HW confirms freq match

/* antenna-mode specific */
extern volatile int64_t  g_antenna_freq;           // fixed freq for antenna mode (Hz)

/* ── UDP config / status (Python ↔ RF HW) ──────────────────────────────── */
#define UDP_CFG_PORT        9998
#define UDP_CFG_MAGIC       0x52464443   // Python→C  config
#define UDP_HW_STATUS_MAGIC 0x52464444   // C→Python  HW status

/* shared layout for config and HW status packets */
typedef struct {
	uint32_t magic;
	int64_t  freq_tx;      // Hz
	int64_t  freq_rx;      // Hz
	int32_t  tx_att[4];    // dB
	int32_t  rx_gain[4];   // dB
} __attribute__((packed)) udp_cfg_pkt_t;

extern volatile int g_cfg_running;

void *udp_cfg_thread(void *arg);

/* send HW status (freq + txatt + rxgain) back to Python */
void udp_send_hw_status(const udp_cfg_pkt_t *status);

#endif /* UDP_SERVER_H */
