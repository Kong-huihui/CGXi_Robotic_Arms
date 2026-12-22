"""Clean gNB-only absolute TX ring experiment, with guarded exact rollback.

No UE paths or lower packet-reader code are accessed. Run only while RF is off,
then rebuild the driver. No process/build is started by this script.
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
    source=a.check_local/'oai_if.c'
    if not source.exists(): source=a.check_local/'gnb_oaiif.c'
else:
    assert root==Path('/home/yuzhuo/fix_oran/hardware_migration_20261113'),root
    source=root/'driver-source/OAI_IF/oai_if.c'
    backup=root/'backup/oai_if.c.before-gnb-only-ring'
    manifest=root/'backup/gnb-only-ring.json'

if a.rollback:
    meta=json.loads(manifest.read_text())
    current=source.read_bytes()
    assert hashlib.sha256(current).hexdigest()==meta['patched_sha256'],'Source changed after patch; refuse overwrite'
    assert hashlib.sha256(backup.read_bytes()).hexdigest()==meta['original_sha256']
    source.write_bytes(backup.read_bytes())
    print('Restored exact pre-experiment gNB writer; UE untouched; rebuild driver before RF')
    raise SystemExit

original=source.read_bytes()
s=original.decode('utf-8')
assert 'dpdkrf_gnb_tx_ring_offset' not in s
start=s.index('\tif (timestamp < slot0_timestamp)',s.index('int32_t trx_dpdkrf_write'))
end=s.index('\n\tif (txaddr_offset + nsamps',start)
old=s[start:end]
assert 'txaddr_offset = timestamp - slot0_timestamp - gloopBackDataDelay;' in old
assert 'txaddr_offset -= g_frame_samples_num;' in old
replacement='''    /* gNB-only: keep the supplier's actual delay93 calibration. */
    if (nsamps<=0 || nsamps>g_frame_samples_num || cc<=0 || cc>8)
        return 0;
    txaddr_offset=dpdkrf_gnb_tx_ring_offset(timestamp,gloopBackDataDelay,g_frame_samples_num);
    if (txaddr_offset<0) return 0;
'''
s=s[:start]+replacement+s[end:]
anchor='#include "dpdkrf_if.h"'
assert s.count(anchor)==1
s=s.replace(anchor,anchor+'\n#include "vendor_rf_gnb_ring.h"',1)
header=Path(__file__).with_name('vendor_rf_gnb_ring.h').read_bytes()
payload=s.encode()
if a.check_local:
    out=a.check_local/'gnb_ring_preview';out.mkdir(exist_ok=True)
    (out/'oai_if.c').write_bytes(payload)
    (out/'vendor_rf_gnb_ring.h').write_bytes(header)
    print('gNB-only transformation passed; remote source untouched')
else:
    assert not backup.exists() and not manifest.exists()
    backup.write_bytes(original)
    manifest.write_text(json.dumps({'original_sha256':hashlib.sha256(original).hexdigest(),
                                   'patched_sha256':hashlib.sha256(payload).hexdigest()},indent=2))
    source.with_name('vendor_rf_gnb_ring.h').write_bytes(header)
    source.write_bytes(payload)
    print('gNB-only absolute ring applied, preserves delay; UE untouched; rebuild driver before RF')
