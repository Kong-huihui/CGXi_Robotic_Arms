"""gNB-only error-print limiter, preserving all error checks and return paths.

DPDKRF_QUIET_HOTPATH=1 keeps the first8 details per error class and counts all
events. Off preserves vendor output policy. Stop RF before applying/rebuilding;
this script never builds, launches RF, edits shared adapters or touches the UE.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re

p = argparse.ArgumentParser()
p.add_argument('--check-local', type=Path)
p.add_argument('--rollback', action='store_true')
a = p.parse_args()
assert not (a.check_local and a.rollback)
root = Path(__file__).resolve().parents[1]
if a.check_local:
    oai = a.check_local / 'gnb_oaiif.c'
    driver = a.check_local / 'gnb_driver.c'
    if not oai.exists(): oai = a.check_local / 'oai_if.c'
    if not driver.exists(): driver = a.check_local / 'dpdkrf_lib.c'
else:
    assert root == Path('/home/yuzhuo/fix_oran/hardware_migration_20261113'), root
    oai = root / 'driver-source/OAI_IF/oai_if.c'
    driver = root / 'driver-source/dpdkrf_lib.c'
    manifest = root / 'backup/quiet-hotpath.json'
    backups = {oai: root / 'backup/oai_if.c.before-quiet-hotpath',
               driver: root / 'backup/dpdkrf_lib.c.before-quiet-hotpath'}
sha = lambda value: hashlib.sha256(value).hexdigest()
if a.rollback:
    meta = json.loads(manifest.read_text())
    for target, backup in backups.items():
        assert sha(target.read_bytes()) == meta[str(target)]['patched_sha256'], 'Later source changes; refuse overwrite'
        assert sha(backup.read_bytes()) == meta[str(target)]['original_sha256']
    for target, backup in backups.items(): target.write_bytes(backup.read_bytes())
    print('Restored exact gNB pre-quiet sources; rebuild before RF')
    raise SystemExit

original = {target: target.read_bytes() for target in (oai, driver)}
s, d = (original[target].decode('utf-8') for target in (oai, driver))
assert 'dpdkrf_hot_error_allow' not in s and 'dpdkrf_hot_error_allow' not in d
anchor = '#include "dpdkrf_if.h"'
assert s.count(anchor) == 1
s = s.replace(anchor, anchor + '\n#define DPDKRF_QUIET_HOTPATH_DEFINE\n#include "../vendor_rf_quiet_hotpath.h"', 1)
anchor = '\tDpdk_device_init(tx_buff, rx_buff, g_packs_per_frame, dpdkLoopCoreId0, startDelay );'
assert s.count(anchor) == 1
s = s.replace(anchor, '\tdpdkrf_quiet_hotpath_configure();\n' + anchor, 1)
for category, prefix in [('DPDKRF_HOT_TX_TIMESTAMP', 'error: timestamp'),
                         ('DPDKRF_HOT_TX_BOUNDS', 'error: txaddr_offset')]:
    pattern = r'(?m)^([ \t]*)(printf\("' + re.escape(prefix) + r'[^\n]+)$'
    matches = list(re.finditer(pattern, s))
    assert len(matches) == 1, f'Requires the original gNB writer error branch: {prefix}'
    s = re.sub(pattern, lambda m: m[1] + f'if (dpdkrf_hot_error_allow({category},1,0))\n'
               + m[1] + '    ' + m[2], s, count=1)

anchor = '#include "dpdkrf_lib.h"'
assert d.count(anchor) == 1
d = d.replace(anchor, anchor + '\n#include "vendor_rf_quiet_hotpath.h"', 1)
rules = [
    (r'if\s*\(\s*\(cntErr\+\+\)\s*<\s*40\s*\)(?=\s*printf\("dpdklib: rx SN error)',
     'if (dpdkrf_hot_error_allow(DPDKRF_HOT_RX_SN,(cntErr++) < 40,0))'),
    (r'if\s*\(\s*cntErr\+\+\s*<\s*40\s*\)(?=\s*\{\s*printf\("dpdklib: rx frame type error)',
     'if (dpdkrf_hot_error_allow(DPDKRF_HOT_RX_FRAME_TYPE,cntErr++ < 40,0))'),
    (r'if\s*\(\s*\(cntErr\+\+\)\s*<\s*40\s*\)(?=\s*printf\("dpdklib: tx error)',
     'if (dpdkrf_hot_error_allow(DPDKRF_HOT_TX_BURST_SHORT,(cntErr++) < 40,(uint64_t)(num_tx-k)))'),
]
for pattern, replacement in rules:
    assert len(re.findall(pattern, d)) == 1, pattern
    d = re.sub(pattern, replacement, d, count=1)
payload = {oai: s.encode('utf-8'), driver: d.encode('utf-8')}
header = Path(__file__).with_name('vendor_rf_quiet_hotpath.h').read_bytes()
if a.check_local:
    out = a.check_local / 'quiet_hotpath_preview'
    out.mkdir(exist_ok=True)
    (out / 'oai_if.c').write_bytes(payload[oai])
    (out / 'dpdkrf_lib.c').write_bytes(payload[driver])
    (out / 'vendor_rf_quiet_hotpath.h').write_bytes(header)
    print('gNB quiet-hotpath transformation passed; remote source untouched')
else:
    assert not manifest.exists()
    for backup in backups.values(): assert not backup.exists()
    for target, backup in backups.items(): backup.write_bytes(original[target])
    manifest.write_text(json.dumps({str(target): {'original_sha256': sha(original[target]),
                                                 'patched_sha256': sha(payload[target])}
                                   for target in payload}, indent=2))
    (root / 'driver-source/vendor_rf_quiet_hotpath.h').write_bytes(header)
    for target, value in payload.items(): target.write_bytes(value)
    print('gNB hotpath error limiter added, default off; rebuild driver before RF')
