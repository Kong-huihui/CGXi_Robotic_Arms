"""Default-off paired UE TX ring layout, fixed1473, preserving write admission.

Requires stopped RF before deployment/rebuild. It does not start/build anything
or touch gNB/shared adapter. Apply with current UE RX generation patch present
or absent. Do not combine with UE delay override or old generic ring patch.
"""
from pathlib import Path
import argparse
import hashlib
import json

p=argparse.ArgumentParser()
p.add_argument('--check-local',type=Path)
p.add_argument('--rollback',action='store_true')
a=p.parse_args()
assert not(a.check_local and a.rollback)
root=Path(__file__).resolve().parents[1]
if a.check_local:
    oai=a.check_local/'ue_oaiif.c';driver=a.check_local/'ue_driver.c'
    if not oai.exists():oai=a.check_local/'oai_if.c'
    if not driver.exists():driver=a.check_local/'dpdkrf_lib.c'
else:
    assert root==Path('/home/kong/fix_oran/hardware_migration_20261113'),root
    libroot=root/'driver-source/dpdkrf_v4/linux_drv'
    oai=libroot/'OAI_IF/oai_if.c';driver=libroot/'dpdkrf_lib.c'
    manifest=root/'backup/ue-paired-tx-layout.json'
    backups={oai:root/'backup/oai_if.c.before-paired-tx-layout',
             driver:root/'backup/dpdkrf_lib.c.before-paired-tx-layout'}
sha=lambda value:hashlib.sha256(value).hexdigest()
if a.rollback:
    meta=json.loads(manifest.read_text())
    for target,backup in backups.items():
        assert sha(target.read_bytes())==meta[str(target)]['patched_sha256'],'Later changes; refuse overwrite'
        assert sha(backup.read_bytes())==meta[str(target)]['original_sha256']
    for target,backup in backups.items():target.write_bytes(backup.read_bytes())
    print('Restored exact pre-layout UE sources; rebuild before RF')
    raise SystemExit

original={target:target.read_bytes() for target in (oai,driver)}
s,d=(original[target].decode('utf-8') for target in (oai,driver))
assert 'dpdkrf_ue_tx_layout_' not in s and 'dpdkrf_ue_tx_layout_' not in d
assert s.count('gloopBackDataDelay = 1473;')==1,'Requires unchanged fixed1473 assignment'
assert 'vendor_rf_ue_loop_delay' not in s,'Do not combine delay experiment'
assert 'txaddr_offset = timestamp - slot0_timestamp;' in s
assert 'txaddr_offset = timestamp - slot0_timestamp - gloopBackDataDelay' not in s
anchor='#include "dpdkrf_if.h"';assert s.count(anchor)==1
s=s.replace(anchor,anchor+'\n#define DPDKRF_UE_TX_LAYOUT_DEFINE\n#include "../vendor_rf_ue_tx_layout.h"',1)
anchor='\tDpdk_device_init(tx_buff, rx_buff, dpdkLoopCoreId0, startDelay );';assert s.count(anchor)==1
s=s.replace(anchor,'\tdpdkrf_ue_tx_layout_configure(antTxNum,antRxNum,dataRate,attl,g_frame_samples_num,SAMPLE_PER_PACKAGE);\n'+anchor,1)
start=s.index('int32_t trx_dpdkrf_write(')
anchor='\n\tif (txaddr_offset + nsamps >= g_frame_samples_num)'
idx=s.index(anchor,start)
assert s[start:idx].count('return 0;')==1,'Original bounds rejection must remain before transform'
s=s[:idx]+'\n    txaddr_offset=dpdkrf_ue_tx_layout_writer_offset(txaddr_offset,nsamps,cc,gloopBackDataDelay);\n'+s[idx:]

anchor='#include "dpdkrf_lib.h"';assert d.count(anchor)==1
d=d.replace(anchor,anchor+'\n#include "vendor_rf_ue_tx_layout.h"',1)
start=d.index('\t\t\t\t\t\tnn = ((txSeqN) % (host->nPackPerFrame)) * mm + gloopBackDataDelay;')
end=d.index('\t\t\t\t\t\tpBufTx[0] = (host->txBuf[0]) + nn;',start)
old=d[start:end]
assert old.count('memcpy(')==2 and 'nn +mm > host->samplsPerFrame' in old
new='''                        if (dpdkrf_ue_aligned_tx_enabled) {
                            nn=dpdkrf_ue_tx_layout_packet_offset(txSeqN,mm,host->nPackPerFrame,host->samplsPerFrame);
                        } else {
'''+old+'''                        }
'''
d=d[:start]+new+d[end:]
payload={oai:s.encode('utf-8'),driver:d.encode('utf-8')}
header=Path(__file__).with_name('vendor_rf_ue_tx_layout.h').read_bytes()
if a.check_local:
    out=a.check_local/'ue_tx_layout_preview';out.mkdir(exist_ok=True)
    (out/'oai_if.c').write_bytes(payload[oai]);(out/'dpdkrf_lib.c').write_bytes(payload[driver])
    (out/'vendor_rf_ue_tx_layout.h').write_bytes(header)
    print('Paired UE TX layout transformation passed; remote source untouched')
else:
    assert not manifest.exists()
    for backup in backups.values():assert not backup.exists()
    for target,backup in backups.items():backup.write_bytes(original[target])
    manifest.write_text(json.dumps({str(target):{'original_sha256':sha(original[target]),
                                               'patched_sha256':sha(payload[target])}
                                   for target in payload},indent=2))
    (libroot/'vendor_rf_ue_tx_layout.h').write_bytes(header)
    for target,value in payload.items():target.write_bytes(value)
    print('Default-off paired UE TX layout installed, delay unchanged1473; rebuild before RF')
