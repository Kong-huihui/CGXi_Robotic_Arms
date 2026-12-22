"""UE-only, optional 1460/1473 calibration comparison; default remains 1473.

Run with RF stopped, then rebuild. Does not modify the UE writer's addressing,
the gNB, the shared adapter, or start/build anything. --check-local is a preview.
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
    source = a.check_local / 'ue_oaiif.c'
    if not source.exists():
        source = a.check_local / 'oai_if.c'
else:
    assert root == Path('/home/kong/fix_oran/hardware_migration_20261113'), root
    source = root / 'driver-source/dpdkrf_v4/linux_drv/OAI_IF/oai_if.c'
    backup = root / 'backup/oai_if.c.before-ue-delay-override'
    manifest = root / 'backup/ue-delay-override.json'

sha = lambda b: hashlib.sha256(b).hexdigest()
if a.rollback:
    meta = json.loads(manifest.read_text())
    assert sha(source.read_bytes()) == meta['patched_sha256'], 'Source changed after patch; refuse overwrite'
    assert sha(backup.read_bytes()) == meta['original_sha256']
    source.write_bytes(backup.read_bytes())
    print('Restored exact UE pre-experiment source; rebuild before RF')
    raise SystemExit

original = source.read_bytes()
s = original.decode('utf-8')
assert 'vendor_rf_ue_loop_delay' not in s
assert 'txaddr_offset = timestamp - slot0_timestamp;' in s, 'Requires original UE ring addressing'
assert 'txaddr_offset = timestamp - slot0_timestamp - gloopBackDataDelay' not in s
needle = 'gloopBackDataDelay = 1473;'
assert s.count(needle) == 1, 'Unexpected UE calibration source'
idx = s.index(needle)
assert 'if ((attl & 0x01)== 0)' in s[max(0, idx - 120):idx]
s = s.replace(needle, 'gloopBackDataDelay = vendor_rf_ue_loop_delay(1473, dataRate, attl);', 1)
anchor = '#include "dpdkrf_if.h"'
assert s.count(anchor) == 1
s = s.replace(anchor, anchor + '\n#include "vendor_rf_ue_delay.h"', 1)
header = Path(__file__).with_name('vendor_rf_ue_delay.h').read_bytes()
payload = s.encode('utf-8')
if a.check_local:
    out = a.check_local / 'ue_delay_preview'
    out.mkdir(exist_ok=True)
    (out / 'oai_if.c').write_bytes(payload)
    (out / 'vendor_rf_ue_delay.h').write_bytes(header)
    print('UE delay-only transformation passed; remote source untouched')
else:
    assert not backup.exists() and not manifest.exists()
    backup.write_bytes(original)
    manifest.write_text(json.dumps({'original_sha256': sha(original),
                                    'patched_sha256': sha(payload),
                                    'default': 1473, 'allowed': [1460, 1473]}, indent=2))
    source.with_name('vendor_rf_ue_delay.h').write_bytes(header)
    source.write_bytes(payload)
    print('Optional UE delay override applied; default 1473; rebuild before RF')
