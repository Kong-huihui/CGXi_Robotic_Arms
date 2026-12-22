"""Optional fixed post-sync RX range; initial acquisition still uses normal thresholds."""
from pathlib import Path
r=Path(__file__).resolve().parents[1]
assert 'kong' in r.parts
p=r/'ran/radio/DPDKRF/dpdkrf_oai.c';s=p.read_text()
assert 'rx_frequency_tuned' not in s
s='#include <stdatomic.h>\nstatic _Atomic int rx_frequency_tuned;\n'+s
anchor='      int effective_shift = rx_shift;'
assert anchor in s
s=s.replace(anchor,anchor+'''
      const char *post_sync = getenv("DPDKRF_RX_AFTER_TUNE_SHIFT");
      if (post_sync && atomic_load_explicit(&rx_frequency_tuned, memory_order_acquire)) {
        char *end=NULL;
        long fixed_shift=strtol(post_sync,&end,10);
        AssertFatal(*post_sync && !*end && fixed_shift>=0 && fixed_shift<=4,
                    "Invalid DPDKRF_RX_AFTER_TUNE_SHIFT (0..4)\\n");
        effective_shift=fixed_shift;
      }
''',1)
start=s.index('int trx_dpdkrf_set_freq(')
at=s.index('    return(0);',start)
s=s[:at]+'''    if (getenv("DPDKRF_RX_AFTER_TUNE_SHIFT")) {
      atomic_store_explicit(&rx_frequency_tuned,1,memory_order_release);
      LOG_I(HW,"DPDKRF_RX_AFTER_TUNE_SHIFT active=%s\\n",getenv("DPDKRF_RX_AFTER_TUNE_SHIFT"));
    }
'''+s[at:]
p.write_text(s)
print('Added opt-in post-sync fixed RX range, activated by the existing frequency correction callback')
