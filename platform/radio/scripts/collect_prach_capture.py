"""Collect only the bounded diagnostic IQ artifacts after both radios exit."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import sys
from remote_ops import connect

case = sys.argv[1]
nic = '--nic' in sys.argv[2:]
assert not sys.argv[2:] or sys.argv[2:] == ['--nic']
assert re.fullmatch('[A-Za-z0-9_-]+', case)


def collect(role):
    client = connect(role)
    user = 'yuzhuo' if role == 'gnb' else 'kong'
    remote = '/home/' + user + '/fix_oran/hardware_migration_20261113/private/' + case
    folder = Path('private_snapshots/recent') / case / role
    result = {'role': role, 'case': case, 'files': {}, 'missing': []}
    try:
        _, out, err = client.exec_command('pgrep -x nr-softmodem; pgrep -x nr-uesoftmodem; true')
        assert not out.read().strip(), 'Radio still active'
        names = ['gnb-rx-40ms.iq16', 'gnb-rx-40ms.json'] if role == 'gnb' else ['prach-tx-capture/capture-completion.json']
        if role == 'ue':
            names += [f'prach-tx-capture/write-{i:02d}{suffix}' for i in range(16)
                      for suffix in ('.json', '-input.iq16', '-scaled.iq16')]
            if nic:
                names += ['prach-nic-capture/nic-capture-completion.json']
                names += [f'prach-nic-capture/target-{i:02d}.json' for i in range(16)]
                names += [f'prach-nic-capture/packet-{i:03d}{suffix}' for i in range(128) for suffix in ('.json', '.bin')]
        for name in names:
            _, out, err = client.exec_command('sudo -n cat ' + remote + '/' + name, timeout=45)
            data = out.read(); err.read()
            if out.channel.recv_exit_status():
                result['missing'].append(name)
                continue
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists(): assert path.read_bytes() == data, 'Previously collected artifact changed'
            else: path.write_bytes(data)
            result['files'][name] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        return result
    finally:
        client.close()


with ThreadPoolExecutor(max_workers=2) as pool:
    result = list(pool.map(collect, ('gnb', 'ue')))
Path('evidence', case + '-capture-collection.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps([{k: row[k] for k in ('role', 'case')} |
                 {'files': len(row['files']), 'missing_count': len(row['missing']), 'first_missing': row['missing'][:5]}
                 for row in result]))
