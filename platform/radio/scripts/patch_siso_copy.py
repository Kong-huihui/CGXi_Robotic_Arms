"""Optional SISO software copy experiment; no wire/protocol changes.

Applies to the isolated gNB only and can follow generation/poll/ring patches.
Default env unset/off preserves copying; rx-skip and tx-zero remain independent
alternatives, with both combining them. Never builds or launches RF.
"""
from pathlib import Path
import argparse,hashlib,json

p=argparse.ArgumentParser()
p.add_argument('--check-local',type=Path)
p.add_argument('--rollback',action='store_true')
a=p.parse_args()
assert not(a.check_local and a.rollback)
root=Path(__file__).resolve().parents[1]
if a.check_local:
    oai=a.check_local/'oai_if.c';driver=a.check_local/'dpdkrf_lib.c'
    if not oai.exists():oai=a.check_local/'gnb_oaiif.c'
    if not driver.exists():driver=a.check_local/'gnb_driver.c'
else:
    assert root==Path('/home/yuzhuo/fix_oran/hardware_migration_20261113'),root
    oai=root/'driver-source/OAI_IF/oai_if.c';driver=root/'driver-source/dpdkrf_lib.c'
    manifest=root/'backup/siso-copy-patch.json'
    backups={oai:root/'backup/oai_if.c.before-siso-copy',driver:root/'backup/dpdkrf_lib.c.before-siso-copy'}

if a.rollback:
    meta=json.loads(manifest.read_text())
    for target,backup in backups.items():
        assert hashlib.sha256(target.read_bytes()).hexdigest()==meta[str(target)]['patched_sha256'],'Later source changes: refuse overwrite'
        assert hashlib.sha256(backup.read_bytes()).hexdigest()==meta[str(target)]['original_sha256']
    for target,backup in backups.items():target.write_bytes(backup.read_bytes())
    print('Exact pre-SISO-copy sources restored; rebuild driver before RF')
    raise SystemExit

original={p:p.read_bytes() for p in [oai,driver]}
s=original[oai].decode('utf-8');d=original[driver].decode('utf-8')
assert 'DPDKRF_GNB_SISO_COPY_DEFINE' not in s and 'vendor_rf_siso_copy.h' not in d
anchor='#include "dpdkrf_if.h"'
assert s.count(anchor)==1
s=s.replace(anchor,anchor+'\n#define DPDKRF_GNB_SISO_COPY_DEFINE\n#include "../vendor_rf_siso_copy.h"',1)
anchor='\tDpdk_device_init(tx_buff, rx_buff, g_packs_per_frame, dpdkLoopCoreId0, startDelay );'
assert s.count(anchor)==1
s=s.replace(anchor,'\tdpdkrf_gnb_siso_copy_configure(antTxNum,antRxNum,dataRate,attl);\n'+anchor,1)
for signature,direction in [
    ('int32_t trx_dpdkrf_read(uint8_t **buff, uint32_t nsamps, uint64_t *timestamp, int cc)','RX'),
    ('int32_t trx_dpdkrf_write(uint8_t **buff, int nsamps, uint64_t timestamp, int cc)','TX')]:
    anchor=signature+'\n{'
    assert s.count(anchor)==1
    s=s.replace(anchor,anchor+'\n    dpdkrf_gnb_siso_copy_require_cc(cc,"'+direction+'");',1)
anchor='#include "dpdkrf_lib.h"'
assert d.count(anchor)==1
d=d.replace(anchor,anchor+'\n#include "vendor_rf_siso_copy.h"',1)
anchor='\t\t\t\t\t\trte_memcpy((host->rxBuf[ant]) + nn, pData, SAMPLE_PER_PACKAGE * 4);'
assert d.count(anchor)==1
d=d.replace(anchor,'\t\t\t\t\t\tif (!(dpdkrf_gnb_copy_mode_get() & DPDKRF_GNB_COPY_RX_SKIP) || ant==0)\n'+anchor,1)
anchor='\t\trte_memcpy(pData, buf[0], SAMPLE_PER_PACKAGE * 4);'
assert d.count(anchor)==1
d=d.replace(anchor,'''        if ((dpdkrf_gnb_copy_mode_get() & DPDKRF_GNB_COPY_TX_ZERO) && ant!=0)
            memset(pData,0,SAMPLE_PER_PACKAGE * 4); /* Every reused mbuf explicitly zeroed. */
        else
'''+anchor,1)
payload={oai:s.encode(),driver:d.encode()}
header=Path(__file__).with_name('vendor_rf_siso_copy.h').read_bytes()
if a.check_local:
    out=a.check_local/'siso_copy_preview';out.mkdir(exist_ok=True)
    (out/'oai_if.c').write_bytes(payload[oai]);(out/'dpdkrf_lib.c').write_bytes(payload[driver])
    (out/'vendor_rf_siso_copy.h').write_bytes(header)
    print('SISO copy transformation passed; remote source untouched')
else:
    assert not manifest.exists()
    for backup in backups.values():assert not backup.exists()
    for target,backup in backups.items():backup.write_bytes(original[target])
    meta={str(p):{'original_sha256':hashlib.sha256(original[p]).hexdigest(),'patched_sha256':hashlib.sha256(payload[p]).hexdigest()} for p in payload}
    manifest.write_text(json.dumps(meta,indent=2))
    (root/'driver-source/vendor_rf_siso_copy.h').write_bytes(header)
    for target,value in payload.items():target.write_bytes(value)
    print('SISO copy modes added, default off; rebuild driver before RF')
