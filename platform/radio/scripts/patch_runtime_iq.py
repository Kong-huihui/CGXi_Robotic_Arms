"""Default-off, sparse runtime IQ range evidence during traffic, including pre-scale RX."""
from pathlib import Path
import re
r=Path(__file__).resolve().parents[1]
p=r/'ran/radio/DPDKRF/dpdkrf_oai.c'
s=p.read_text()
old='  if (!getenv("DPDKRF_IQ_DIAGNOSTICS")'
start=s.index(old);end=s.index('\n',start)
s=s[:start]+'  if (!getenv("DPDKRF_IQ_DIAGNOSTICS") || (count > 10 && count % 2003 != 0)) return;'+s[end:]
s=s.replace('  int peak = 0, nonzero = 0;', '  int peak = 0, nonzero = 0, above8191 = 0, near_rail = 0;',1)
s=s.replace('    nonzero += v != 0;', '    nonzero += v != 0;\n    above8191 += abs(v) > 8191;\n    near_rail += abs(v) >= 32760;',1)
s=s.replace('peak=%d nonzero=%d\\n",\n        direction, count, nsamps, sqrt(energy/(nsamps*2)), peak, nonzero);','peak=%d nonzero=%d above8191=%d near_rail=%d\\n",\n        direction, count, nsamps, sqrt(energy/(nsamps*2)), peak, nonzero, above8191, near_rail);',1)
assert 'near_rail=%d' in s
if 'kong' in r.parts:
 needle='    if (rr > 0) {\n      static int rx_shift = -1;'
 assert needle in s
 s=s.replace(needle,'    if (rr > 0) {\n      static unsigned long raw_rx_calls;\n      iq_diagnostics("RX_RAW", buff1[0], rr, ++raw_rx_calls);\n      static int rx_shift = -1;',1)
p.write_text(s)
print('Enabled sparse runtime IQ diagnostics behind existing opt-in')
