"""Optional isolated-gNB poll/burst diagnostics and RX burst size experiment.

Apply after patch_tx_generation.py; anchors are independent of that patch.
This script does not build libraries or start RF processes.
"""
from pathlib import Path
import argparse

p = argparse.ArgumentParser()
p.add_argument('--check-local', type=Path)
a = p.parse_args()
root = Path(__file__).resolve().parents[1]
if a.check_local:
    driver = a.check_local / 'dpdkrf_lib.c'
    if not driver.exists():
        driver = a.check_local / 'gnb_driver.c'
else:
    assert root == Path('/home/yuzhuo/fix_oran/hardware_migration_20261113'), root
    driver = root / 'driver-source/dpdkrf_lib.c'

s = driver.read_text(encoding='utf-8')
assert 'vendor_rf_poll_burst.h' not in s
replacements = [
    ('#include "dpdkrf_lib.h"', '#include "dpdkrf_lib.h"\n#include "vendor_rf_poll_burst.h"'),
    ('    const int control_only = getenv("DPDKRF_CONTROL_ONLY") != NULL;',
     '    struct dpdkrf_poll_diag poll_diag;\n'
     '    const unsigned rx_burst_limit=dpdkrf_poll_configure(&poll_diag);\n'
     '    const int control_only = getenv("DPDKRF_CONTROL_ONLY") != NULL;'),
    ('rte_eth_rx_burst(sockIdx, 0, rxp, RXTX_SIZE)',
     'rte_eth_rx_burst(sockIdx, 0, rxp, rx_burst_limit)'),
    ('\t\t\tif (num_recvd > 0)\n\t\t\t{\n',
     '\t\t\tif (num_recvd > 0)\n\t\t\t{\n'
     '                dpdkrf_poll_begin(&poll_diag,(unsigned)num_recvd);\n'),
    ('\t\t\t}\n\t\t\telse\n\t\t\t{\n\t\t\t\tlogBuf[sockIdx*4+2] ++;',
     '                dpdkrf_poll_end(&poll_diag);\n'
     '\t\t\t}\n\t\t\telse\n\t\t\t{\n\t\t\t\tlogBuf[sockIdx*4+2] ++;'),
]
for old, new in replacements:
    assert s.count(old) == 1, (old, s.count(old))
    s = s.replace(old, new, 1)
header = Path(__file__).with_name('vendor_rf_poll_burst.h').read_bytes()
if a.check_local:
    out = a.check_local / 'poll_burst_preview'
    out.mkdir(exist_ok=True)
    (out / 'dpdkrf_lib.c').write_bytes(s.encode())
    (out / 'vendor_rf_poll_burst.h').write_bytes(header)
    print('Local poll/burst anchors passed; remote source untouched')
else:
    backup = root / 'backup/dpdkrf_lib.c.before-poll-burst'
    assert not backup.exists(), backup
    backup.write_bytes(driver.read_bytes())
    (root / 'driver-source/vendor_rf_poll_burst.h').write_bytes(header)
    driver.write_bytes(s.encode())
    print('gNB poll diagnostics added: default off; default RX burst limit remains 64')
