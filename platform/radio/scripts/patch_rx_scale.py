"""Explicit saturating RX scale at the DPDKRF adapter, default unchanged."""
from pathlib import Path
r=Path(__file__).resolve().parents[1]/'ran'
p=r/'radio/DPDKRF/dpdkrf_oai.c';s=p.read_text()
assert 'DPDKRF_RX_SHIFT' not in s
anchor='    if (rr > 0) {\n      static unsigned long rx_calls;'
assert anchor in s
s=s.replace(anchor,'''    if (rr > 0) {
      static int rx_shift = -1;
      if (rx_shift < 0) {
        const char *value = getenv("DPDKRF_RX_SHIFT");
        char *end = NULL;
        long shift = value ? strtol(value, &end, 10) : 0;
        AssertFatal(!value || (*value && !*end && shift >= 0 && shift <= 4),
                    "Invalid DPDKRF_RX_SHIFT (0..4)\\n");
        rx_shift = shift;
        LOG_I(HW, "DPDKRF_RX_SCALE shift=%d digital_gain_db=%.3f\\n", rx_shift, rx_shift*6.020599913);
      }
      if (rx_shift) {
        unsigned clipped = 0;
        for (int channel = 0; channel < cc; channel++) {
          int16_t *iq = buff1[channel];
          for (int j = 0; j < rr*2; j++) {
            int32_t value = (int32_t)iq[j] * (1 << rx_shift);
            if (value > INT16_MAX) { value = INT16_MAX; clipped++; }
            if (value < INT16_MIN) { value = INT16_MIN; clipped++; }
            iq[j] = value;
          }
        }
        static unsigned reports;
        if (clipped && reports++ < 8) LOG_W(HW, "DPDKRF_RX_SCALE clipped=%u\\n", clipped);
      }
      static unsigned long rx_calls;''')
p.write_text(s)
