from pathlib import Path
r=Path(__file__).resolve().parents[1]/'ran/radio/DPDKRF'
p=r/'dpdkrf_oai.c';s=p.read_text()
assert 'iq_diagnostics(' not in s
point='int num_devices = 0;'
code='''
static void iq_diagnostics(const char *direction, const int16_t *samples, int nsamps, unsigned long count) {
  if (!getenv("DPDKRF_IQ_DIAGNOSTICS") || (count != 10 && count != 1000 && count != 10000)) return;
  double energy = 0;
  int peak = 0, nonzero = 0;
  for (int i = 0; i < nsamps * 2; ++i) {
    int v = samples[i];
    energy += (double)v * v;
    if (abs(v) > peak) peak = abs(v);
    nonzero += v != 0;
  }
  LOG_I(HW, "DPDKRF_IQ %s call=%lu samples=%d rms=%.3f peak=%d nonzero=%d\\n",
        direction, count, nsamps, sqrt(energy/(nsamps*2)), peak, nonzero);
}
'''
s=s.replace(point,point+'\n'+code)
s=s.replace('    if (rr > 0) {','''    if (rr > 0) {
      static unsigned long rx_calls;
      iq_diagnostics("RX", buff1[0], rr, ++rx_calls);''')
s=s.replace('  uint64_t hardware_timestamp;','''  static unsigned long tx_calls;
  iq_diagnostics("TX", (const int16_t *)scaled_tx[0], nsamps, ++tx_calls);
  uint64_t hardware_timestamp;''')
s=s.replace('    //trx_dpdkrf_getInfo(0);','    trx_dpdkrf_getInfo(0);')
p.write_text(s)
print('Added bounded opt-in I/Q statistics and board information query')
