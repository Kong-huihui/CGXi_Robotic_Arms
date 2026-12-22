"""Create a private adapter candidate; never deploy or run radio."""
from pathlib import Path
import hashlib, json, difflib
HERE=Path(__file__).resolve().parent
SRC=HERE/'source/prach_capture_baseline/adapter/dpdkrf_oai.c'
OUT=HERE/'prach_capture_candidate'
BASE_SHA='2f9d29a3d5e498d73f67b0aa7151c2ea56030b50e713d044a0b7b69e6a3ea817'

def transform(s):
    anchor='#include "common/utils/LOG/vcd_signal_dumper.h"'
    assert s.count(anchor)==1
    s=s.replace(anchor,anchor+'\n#include "vendor_rf_ue_tx_capture.h"')
    anchor='  uint8_t *buff[4];\n  for (int i = 0; i < cc; ++i) {'
    assert s.count(anchor)==1
    s=s.replace(anchor,'  const int capture_write = utxc_wanted((unsigned)nsamps, cc);\n  unsigned capture_nonzero = 0;\n'+anchor)
    loop='''    for (int j = 0; j < nsamps * 2; ++j) {
      int32_t value = (int32_t)source[j] * 16;
      if (value > INT16_MAX) { value = INT16_MAX; clipped++; }
      if (value < INT16_MIN) { value = INT16_MIN; clipped++; }
      scaled_tx[i][j] = (uint16_t)(int16_t)value;
    }'''
    assert s.count(loop)==1
    capturing=loop.replace('      int32_t value =', '      capture_nonzero |= (unsigned)(uint16_t)source[j];\n      int32_t value =')
    # OFF retains the original loop, without per-component capture branches.
    s=s.replace(loop,'    if (!capture_write) {\n'+loop+'\n    } else {\n'+capturing+'\n    }')
    anchor='  return trx_dpdkrf_write(buff, nsamps, hardware_timestamp, cc);'
    assert s.count(anchor)==1
    s=s.replace(anchor,'''  const int lower_result = trx_dpdkrf_write(buff, nsamps, hardware_timestamp, cc);
  if (capture_write && capture_nonzero)
    utxc_copy(buff1[0], (const int16_t *)scaled_tx[0], (unsigned)nsamps,
              timestamp, hardware_timestamp, cc, flags, lower_result);
  return lower_result;''')
    anchor='int device_init(openair0_device_t *device, openair0_config_t *openair0_cfg) {'
    assert s.count(anchor)==1
    s=s.replace(anchor,anchor+'\n  utxc_init();')
    return s

def main():
    b=SRC.read_bytes();assert hashlib.sha256(b).hexdigest()==BASE_SHA
    s=b.decode();new=transform(s);OUT.mkdir(exist_ok=True)
    out=OUT/'dpdkrf_oai.c';out.write_text(new,encoding='utf-8',newline='\n')
    patch=''.join(difflib.unified_diff(s.splitlines(True),new.splitlines(True),fromfile='a/radio/DPDKRF/dpdkrf_oai.c',tofile='b/radio/DPDKRF/dpdkrf_oai.c'))
    (OUT/'ue-tx-capture.patch').write_text(patch,encoding='utf-8',newline='\n')
    info={'baseline_sha256':BASE_SHA,'candidate_sha256':hashlib.sha256(out.read_bytes()).hexdigest(),'header_sha256':hashlib.sha256((OUT/'vendor_rf_ue_tx_capture.h').read_bytes()).hexdigest(),'max_records':16,'max_complex_samples_per_record':65536,'max_iq_bytes':16*65536*8,'enabled_env':'DPDKRF_UE_TX_CAPTURE_DIR','default':'unset: no allocation, exit handler, or per-component capture branch','main_changed':False,'lower_changed':False,'capture_layer':'adapter input + scaled output after original lower call returned','limitations':['Only first16 nonzero SISO writes; not necessarily PRACH until correlated with main log.','Copy after lower return adds bounded work to the RF writer before its next call.','NIC submission and FPGA/RF output are not established.','Exporter runs only at normal process exit; abort or SIGKILL leaves no completion receipt.','Capture must use dedicated empty private0700 directory.']}
    (OUT/'manifest.json').write_text(json.dumps(info,indent=2)+'\n');print(json.dumps(info,indent=2))
if __name__=='__main__':main()
