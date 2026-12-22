"""Optional block gain with 14-bit headroom; preserve desired gain on weak SSB."""
from pathlib import Path
p=Path(__file__).resolve().parents[1]/'ran/radio/DPDKRF/dpdkrf_oai.c'
s=p.read_text();assert 'DPDKRF_RX_HEADROOM' not in s
anchor='''      if (rx_shift) {
        unsigned clipped = 0;'''
assert anchor in s
s=s.replace(anchor,'''      int effective_shift = rx_shift;
      if (getenv("DPDKRF_RX_HEADROOM")) {
        int32_t peak = 0;
        for (int channel = 0; channel < cc; channel++) {
          const int16_t *iq = buff1[channel];
          for (int j = 0; j < rr*2; j++) {
            int32_t magnitude = iq[j] < 0 ? -(int32_t)iq[j] : iq[j];
            if (magnitude > peak) peak = magnitude;
          }
        }
        while (effective_shift > -2 &&
               (effective_shift >= 0 ? peak*(1 << effective_shift) : peak/(1 << -effective_shift)) > 8191)
          effective_shift--;
        static unsigned reports;
        if (effective_shift != rx_shift && reports++ < 12)
          LOG_I(HW, "DPDKRF_RX_HEADROOM raw_peak=%d requested=%d effective=%d\\n", peak, rx_shift, effective_shift);
      }
      if (effective_shift) {
        unsigned clipped = 0;''')
s=s.replace('int32_t value = (int32_t)iq[j] * (1 << rx_shift);','int32_t value = effective_shift >= 0 ? (int32_t)iq[j] * (1 << effective_shift) : (int32_t)iq[j] / (1 << -effective_shift);')
p.write_text(s)
