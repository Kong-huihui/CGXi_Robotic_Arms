"""Minimal upgrade for already-installed SISO copy patch; never rebuilds/starts RF.

Only changes two driver predicates and the header. Leaves OAI, previous SISO
backups/manifest, quiet-hotpath and packet-address changes intact. Exact guarded
rollback restores the former header and two-predicate source snapshot.
"""
from pathlib import Path
import argparse, hashlib, json

p=argparse.ArgumentParser()
p.add_argument('--check-local',type=Path)
p.add_argument('--rollback',action='store_true')
a=p.parse_args()
assert not(a.check_local and a.rollback)
root=Path(__file__).resolve().parents[1]
if a.check_local:
    driver=a.check_local/'dpdkrf_lib.c'
    header_path=a.check_local/'vendor_rf_siso_copy.h'
else:
    assert root==Path('/home/yuzhuo/fix_oran/hardware_migration_20261113'),root
    driver=root/'driver-source/dpdkrf_lib.c'
    header_path=root/'driver-source/vendor_rf_siso_copy.h'
    manifest=root/'backup/siso-copy-both-upgrade.json'
    backups={driver:root/'backup/dpdkrf_lib.c.before-siso-both-upgrade',
             header_path:root/'backup/vendor_rf_siso_copy.h.before-siso-both-upgrade'}

sha=lambda b:hashlib.sha256(b).hexdigest()
if a.rollback:
    meta=json.loads(manifest.read_text())
    for target,backup in backups.items():
        assert sha(target.read_bytes())==meta[str(target)]['patched_sha256'],'Later change: refuse overwrite'
        assert sha(backup.read_bytes())==meta[str(target)]['original_sha256']
    for target,backup in backups.items():target.write_bytes(backup.read_bytes())
    print('Pre-both SISO driver/header restored; rebuild driver before RF')
    raise SystemExit

original={x:x.read_bytes() for x in (driver,header_path)}
d=original[driver].decode('utf-8')
h=original[header_path].decode('utf-8')
assert 'DPDKRF_GNB_COPY_BOTH' not in h,'Already upgraded; refuse repeat/backup overwrite'
for old,new in [
    ('dpdkrf_gnb_copy_mode_get()!=DPDKRF_GNB_COPY_RX_SKIP',
     '!(dpdkrf_gnb_copy_mode_get() & DPDKRF_GNB_COPY_RX_SKIP)'),
    ('dpdkrf_gnb_copy_mode_get()==DPDKRF_GNB_COPY_TX_ZERO',
     '(dpdkrf_gnb_copy_mode_get() & DPDKRF_GNB_COPY_TX_ZERO)')]:
    assert d.count(old)==1,(old,d.count(old))
    d=d.replace(old,new,1)
new_header=Path(__file__).with_name('vendor_rf_siso_copy.h').read_bytes()
assert b'DPDKRF_GNB_COPY_BOTH' in new_header
payload={driver:d.encode('utf-8'),header_path:new_header}
if a.check_local:
    out=a.check_local/'siso_both_upgrade_preview';out.mkdir(exist_ok=True)
    for target,value in payload.items():(out/target.name).write_bytes(value)
    print('Two-predicate/header SISO both upgrade passed; remote untouched')
else:
    assert not manifest.exists()
    for backup in backups.values():assert not backup.exists()
    for target,backup in backups.items():backup.write_bytes(original[target])
    manifest.write_text(json.dumps({str(x):{'original_sha256':sha(original[x]),
        'patched_sha256':sha(payload[x])} for x in payload},indent=2))
    for target,value in payload.items():target.write_bytes(value)
    print('SISO both enabled as optional choice; off remains default; rebuild before RF')
