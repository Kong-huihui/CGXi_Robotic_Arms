"""UE-only RX provenance instrumentation; default off, no shared-adapter edits.

Run with RF stopped and rebuild afterward. This script never builds or starts
RF. Logical bank0 follows the existing physical-port exchange mapping.
"""
from pathlib import Path
import argparse
import hashlib
import json

p = argparse.ArgumentParser()
p.add_argument('--check-local', type=Path)
p.add_argument('--rollback', action='store_true')
a = p.parse_args()
assert not (a.check_local and a.rollback)
root = Path(__file__).resolve().parents[1]
if a.check_local:
    oai = a.check_local / 'ue_oaiif.c'
    driver = a.check_local / 'ue_driver.c'
    if not oai.exists(): oai = a.check_local / 'oai_if.c'
    if not driver.exists(): driver = a.check_local / 'dpdkrf_lib.c'
else:
    assert root == Path('/home/kong/fix_oran/hardware_migration_20261113'), root
    libroot = root / 'driver-source/dpdkrf_v4/linux_drv'
    oai = libroot / 'OAI_IF/oai_if.c'
    driver = libroot / 'dpdkrf_lib.c'
    manifest = root / 'backup/ue-rx-generation.json'
    backups = {oai: root / 'backup/oai_if.c.before-ue-rx-generation',
               driver: root / 'backup/dpdkrf_lib.c.before-ue-rx-generation'}
sha = lambda value: hashlib.sha256(value).hexdigest()
if a.rollback:
    meta = json.loads(manifest.read_text())
    for target, backup in backups.items():
        assert sha(target.read_bytes()) == meta[str(target)]['patched_sha256'], 'Later source changes; refuse overwrite'
        assert sha(backup.read_bytes()) == meta[str(target)]['original_sha256']
    for target, backup in backups.items(): target.write_bytes(backup.read_bytes())
    print('Restored exact UE pre-diagnostic sources; rebuild before RF')
    raise SystemExit

original = {target: target.read_bytes() for target in (oai, driver)}
s, d = (original[target].decode('utf-8') for target in (oai, driver))
assert 'ue_rxgen_' not in s and 'ue_rxgen_' not in d
anchor = '#include "dpdkrf_if.h"'
assert s.count(anchor) == 1
s = s.replace(anchor, anchor + '\n#define DPDKRF_UE_RXGEN_DEFINE\n#include "../vendor_rf_ue_rx_generation.h"', 1)
anchor = '\tDpdk_device_init(tx_buff, rx_buff, dpdkLoopCoreId0, startDelay );'
assert s.count(anchor) == 1
s = s.replace(anchor, '\tue_rxgen_configure(antTxNum,antRxNum,dataRate,attl,g_frame_samples_num,SAMPLE_PER_PACKAGE);\n' + anchor, 1)
start = s.index('int32_t trx_dpdkrf_read(uint8_t **buff, uint32_t nsamps, uint64_t *timestamp, int cc)')
end = s.index('int32_t trx_dpdkrf_write', start)
part = s[start:end]
anchor = '\tclock_gettime(CLOCK_REALTIME,&time_start1);'
assert part.count(anchor) == 1
part = part.replace(anchor, '    static ue_rxgen_read_window ue_rxgen_window;\n'
                    '    ue_rxgen_read_begin(&ue_rxgen_window,rx_stamps_old,(unsigned)rx_addr_offet,nsamps,cc);\n' + anchor, 1)
anchor = '\t*timestamp = rx_stamps_old;'
assert part.count(anchor) == 1
part = part.replace(anchor, '    ue_rxgen_read_end(&ue_rxgen_window);\n' + anchor, 1)
s = s[:start] + part + s[end:]

anchor = '#include "dpdkrf_lib.h"'
assert d.count(anchor) == 1
d = d.replace(anchor, anchor + '\n#include "vendor_rf_ue_rx_generation.h"', 1)
anchor = '\t\t\t\t\t\trte_memcpy((host->rxBuf[0]) + nn, pData, mm * sizeof(int32_t));'
assert d.count(anchor) == 1
d = d.replace(anchor, '                        if (sockIdx==0)\n'
              '                            ue_rxgen_packet_begin(rxSeqN,(unsigned)nn,(unsigned)mm,(unsigned)host->nPackPerFrame,(unsigned)host->samplsPerFrame);\n' + anchor, 1)
anchor = '\t\t\t\t\t\trte_memcpy((host->rxBuf[1]) + nn, pData + mm, mm * sizeof(int32_t));'
assert d.count(anchor) == 1
d = d.replace(anchor, anchor + '\n                        if (sockIdx==0) ue_rxgen_packet_end(rxSeqN);', 1)
payload = {oai: s.encode('utf-8'), driver: d.encode('utf-8')}
header = Path(__file__).with_name('vendor_rf_ue_rx_generation.h').read_bytes()
if a.check_local:
    out = a.check_local / 'ue_rx_generation_preview'
    out.mkdir(exist_ok=True)
    (out / 'oai_if.c').write_bytes(payload[oai])
    (out / 'dpdkrf_lib.c').write_bytes(payload[driver])
    (out / 'vendor_rf_ue_rx_generation.h').write_bytes(header)
    print('UE RX-generation transformation passed; remote source untouched')
else:
    assert not manifest.exists()
    for backup in backups.values(): assert not backup.exists()
    for target, backup in backups.items(): backup.write_bytes(original[target])
    manifest.write_text(json.dumps({str(target): {'original_sha256': sha(original[target]),
                                                 'patched_sha256': sha(payload[target])}
                                    for target in payload}, indent=2))
    (libroot / 'vendor_rf_ue_rx_generation.h').write_bytes(header)
    for target, value in payload.items(): target.write_bytes(value)
    print('UE RX provenance instrumentation added, default off; rebuild driver before RF')
