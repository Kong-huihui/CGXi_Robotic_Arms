"""Upgrade deployed v1 generation diagnostic to account for actual TX delay.

The supplier sets gloopBackDataDelay=93 AFTER initial startup prints zero.
Only diagnostic arguments/header are changed; IQ and timing remain unchanged.
"""
from pathlib import Path

root=Path(__file__).resolve().parents[1]
assert root==Path('/home/yuzhuo/fix_oran/hardware_migration_20261113'),root
source=root/'driver-source/OAI_IF/oai_if.c'
header=root/'driver-source/vendor_rf_tx_generation.h'
s=source.read_text(encoding='utf-8')
old='dpdkrf_gen_publish((unsigned)txaddr_offset,(unsigned)nsamps,timestamp);'
new='dpdkrf_gen_publish((unsigned)txaddr_offset,(unsigned)nsamps,timestamp,gloopBackDataDelay);'
assert s.count(old)==1
payload=Path(__file__).with_name('vendor_rf_tx_generation.h').read_bytes()
assert b'version=2' in payload
backups=[(source,root/'backup/oai_if.c.before-tx-generation-v2'),
         (header,root/'backup/vendor_rf_tx_generation.h.v1')]
for original,backup in backups:
    assert original.exists() and not backup.exists(),backup
for original,backup in backups:
    backup.write_bytes(original.read_bytes())
header.write_bytes(payload)
source.write_bytes(s.replace(old,new,1).encode())
print('Diagnostic v2: use actual published loop delay; separate 2-detail budgets per failure class')
