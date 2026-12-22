"""Root-reviewed, gNB-only optional instrumentation. Invoke on the isolated gNB tree.
Copy vendor_rf_tx_generation.h alongside this script before invoking.
Use --check-local DIRECTORY to validate against read-only local source snapshots.
"""
from pathlib import Path
import argparse
p=argparse.ArgumentParser()
p.add_argument('--check-local',type=Path)
a=p.parse_args()
root=Path(__file__).resolve().parents[1]
if a.check_local:
    oai=a.check_local/'gnb_oaiif.c';driver=a.check_local/'gnb_driver.c'
else:
    assert root==Path('/home/yuzhuo/fix_oran/hardware_migration_20261113'),root
    oai=root/'driver-source/OAI_IF/oai_if.c';driver=root/'driver-source/dpdkrf_lib.c'
s=oai.read_text(encoding='utf-8');d=driver.read_text(encoding='utf-8')
assert 'DPDKRF_TX_GEN_DEFINE' not in s and 'dpdkrf_gen_snapshot' not in d
s='#ifndef _GNU_SOURCE\n#define _GNU_SOURCE\n#endif\n#define DPDKRF_TX_GEN_DEFINE\n#include "../vendor_rf_tx_generation.h"\n'+s
anchor='\tDpdk_device_init(tx_buff, rx_buff, g_packs_per_frame, dpdkLoopCoreId0, startDelay );'
assert s.count(anchor)==1
s=s.replace(anchor,'\tdpdkrf_gen_configure(g_frame_samples_num, SAMPLE_PER_PACKAGE, gloopBackDataDelay);\n'+anchor,1)
anchor='\ttxtime_late = (int64_t)timestamp - lastFrameIdxTx[0] * SAMPLE_PER_PACKAGE;'
assert s.count(anchor)==1
s=s.replace(anchor,'\tif (cc>0) dpdkrf_gen_publish((unsigned)txaddr_offset,(unsigned)nsamps,timestamp,gloopBackDataDelay);\n'+anchor,1)
d='#ifndef _GNU_SOURCE\n#define _GNU_SOURCE\n#endif\n#include "vendor_rf_tx_generation.h"\n'+d
anchor='\t\t\t\t\t\tif (!control_only) txp[num_tx] = dpdk_dataPack(host, pBufTx, 0, txSeqN);'
assert d.count(anchor)==1
d=d.replace(anchor,'''                        if (!control_only) {
                            if (dpdkrf_gen_enabled && (txSeqN&7)==0) {
                                uint64_t tags[DPDKRF_GEN_PROBES];
                                const uint64_t sample=(txSeqN>>3)*SAMPLE_PER_PACKAGE;
                                dpdkrf_gen_snapshot(sample,tags);
                                txp[num_tx]=dpdk_dataPack(host,pBufTx,0,txSeqN);
                                dpdkrf_gen_observe(sample,tags);
                            } else txp[num_tx]=dpdk_dataPack(host,pBufTx,0,txSeqN);
                        }''',1)
header=Path(__file__).with_name('vendor_rf_tx_generation.h').read_bytes()
if a.check_local:
    out=a.check_local/'generation_preview';out.mkdir(exist_ok=True)
    (out/'oai_if.c').write_bytes(s.encode());(out/'dpdkrf_lib.c').write_bytes(d.encode())
    (out/'vendor_rf_tx_generation.h').write_bytes(header)
    print('Local transformation assertions passed; remote source untouched')
else:
    # Both transformations were validated before any write.
    for original in [oai,driver]:
        backup=root/'backup'/(original.name+'.before-tx-generation')
        assert not backup.exists(),backup
    for original in [oai,driver]:
        (root/'backup'/(original.name+'.before-tx-generation')).write_bytes(original.read_bytes())
    (root/'driver-source/vendor_rf_tx_generation.h').write_bytes(header)
    oai.write_bytes(s.encode());driver.write_bytes(d.encode())
    print('gNB generation tags added; disabled unless DPDKRF_TX_GENERATION_DIAG=1')
