from pathlib import Path
r=Path(__file__).resolve().parents[1]/'ran'
p=r/'radio/DPDKRF/dpdkrf_oai.c';s=p.read_text()
before='''    const uint16_t *source = buff1[i];
    for (int j = 0; j < nsamps * 2; ++j)
      scaled_tx[i][j] = (uint16_t)(source[j] << 4);'''
after='''    const int16_t *source = buff1[i];
    unsigned clipped = 0;
    for (int j = 0; j < nsamps * 2; ++j) {
      int32_t value = (int32_t)source[j] * 16;
      if (value > INT16_MAX) { value = INT16_MAX; clipped++; }
      if (value < INT16_MIN) { value = INT16_MIN; clipped++; }
      scaled_tx[i][j] = (uint16_t)(int16_t)value;
    }
    static unsigned reports;
    if (clipped && reports++ < 8) LOG_W(HW, "DPDKRF_TX_SCALE clipped=%u samples=%d\\n", clipped, nsamps*2);'''
assert before in s;s=s.replace(before,after);p.write_text(s)
