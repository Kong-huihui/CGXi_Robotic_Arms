from pathlib import Path
r=Path(__file__).resolve().parents[1]/'ran/radio/DPDKRF'
p=r/'dpdkrf_oai.c'
s=p.read_text()
assert 'dpdkrf_rx_timestamp' not in s
s='#include "dpdkrf_timestamp.h"\nstatic dpdkrf_epoch_t radio_epoch;\n'+s
before='\tint32_t rr = trx_dpdkrf_read((uint8_t **)buff, nsamps, (uint64_t *)ptimestamp,cc);'
after=before+'''
    if (rr > 0) {
      uint64_t relative;
      AssertFatal(dpdkrf_rx_timestamp(&radio_epoch, *ptimestamp, &relative),
                  "DPDKRF hardware timestamp regressed before initial epoch\\n");
      *ptimestamp = relative;
    }'''
assert before in s
s=s.replace(before,after)
before='  return trx_dpdkrf_write(buff, nsamps, timestamp, cc);'
after='''  uint64_t hardware_timestamp;
  AssertFatal(dpdkrf_tx_timestamp(&radio_epoch, timestamp, &hardware_timestamp),
              "DPDKRF TX before RX epoch initialization or timestamp overflow\\n");
  return trx_dpdkrf_write(buff, nsamps, hardware_timestamp, cc);'''
assert before in s
p.write_text(s.replace(before,after))
print('Added reversible RF timestamp epoch translation; scheduler unchanged')
