"""Read-only fetch of the small RLC unit-test surface; never changes remote files."""
import hashlib
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from remote_ops import connect

ROOT = '/home/yuzhuo/fix_oran/hardware_migration_20261113/ran'
DEST = Path(__file__).parent / 'source'
FILES = [
    'openair2/LAYER2/nr_rlc/' + p for p in (
        'nr_rlc_entity_am.c', 'nr_rlc_entity_am.h', 'nr_rlc_entity.c',
        'nr_rlc_entity.h', 'nr_rlc_entity_um.c', 'nr_rlc_entity_um.h',
        'nr_rlc_entity_tm.c', 'nr_rlc_entity_tm.h', 'nr_rlc_pdu.c', 'nr_rlc_pdu.h',
        'nr_rlc_sdu.c', 'nr_rlc_sdu.h', 'nr_rlc_rx_manager.c', 'nr_rlc_rx_manager.h',
        'Makefile', 'tests/Makefile', 'tests/test.c', 'tests/time_stat.c',
        'tests/test_nr_rlc_am_entity.cpp', 'tests/CMakeLists.txt',
    )
] + [
    'common/utils/time_stat.h', 'common/utils/assertions.h',
    'common/utils/LOG/log.h', 'common/utils/utils.h', 'common/platform_types.h',
]

def main():
    client = connect('gnb')
    results = []
    try:
        sftp = client.open_sftp()
        for name in FILES:
            with sftp.open(ROOT + '/' + name, 'rb') as f:
                data = f.read()
            dest = DEST / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            results.append({'path': name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
        sftp.close()
    finally:
        client.close()
    (DEST.parent / 'source_manifest.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    print(json.dumps({'fetched': len(results), 'remote_changes': False}))

if __name__ == '__main__':
    main()
