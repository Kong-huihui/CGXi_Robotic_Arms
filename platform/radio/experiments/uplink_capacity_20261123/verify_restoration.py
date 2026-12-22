"""Read back the pre-test deployment files on both idle hosts."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shlex
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from remote_ops import run


CHECK = r'''
import hashlib
import json
from pathlib import Path
import subprocess
import sys

expected=json.loads(sys.argv[1]); files={}
for name, target in expected.items():
    digest=hashlib.sha256()
    with Path(name).open('rb') as source:
        for block in iter(lambda: source.read(1048576), b''):
            digest.update(block)
    files[name]=digest.hexdigest()==target
processes={}
for name in ('nr-softmodem','nr-uesoftmodem','iperf3'):
    processes[name]=subprocess.run(['pgrep','-x',name],stdout=subprocess.DEVNULL).returncode==1
supervisors=[]
for proc in Path('/proc').glob('[0-9]*'):
    try:
        command=(proc/'cmdline').read_bytes().split(b'\0')
    except (FileNotFoundError, ProcessLookupError):
        continue
    if len(command)>2 and command[1].endswith(b'/radio_session.py') and command[2] in (b'gnb',b'ue'):
        supervisors.append(int(proc.name))
congestion=subprocess.check_output(['sysctl','-n','net.ipv4.tcp_congestion_control'],text=True).strip()
print(json.dumps({'verified_files':sum(files.values()),'expected_files':len(files),
                  'mismatches':[name for name,passed in files.items() if not passed],
                  'processes_absent':processes,'radio_supervisors':supervisors,'default_tcp_congestion':congestion}))
'''


def read_back(role, expected):
    command = shlex.join(['sudo', '-n', 'python3', '-c', CHECK, json.dumps(expected)])
    result = run(role, command, 45)
    if result.get('exit') != 0:
        raise RuntimeError(f'{role} restoration readback failed')
    return json.loads(result['stdout'])


if __name__ == '__main__':
    baseline = json.loads((HERE / 'baseline-public.json').read_bytes())
    energy = json.loads((HERE / 'pusch_energy/transaction-restore.json').read_bytes())
    tx_fine = json.loads((HERE / 'tx_fine/restore.json').read_bytes())
    assert energy['status'] == 'restored_RF_OFF' and tx_fine['phase'] == 'restored'
    roots = {'gnb': '/home/yuzhuo/fix_oran/hardware_migration_20261113',
             'ue': '/home/kong/fix_oran/hardware_migration_20261113'}
    file_shas = {role: {name: row['sha256'] for name, row in host['files'].items()}
                for role, host in baseline['hosts'].items()}
    additions = {'gnb': energy['verified_file_shas'], 'ue': tx_fine['files']}
    dci_restore = HERE / 'ue_dci/transaction-restore.json'
    if dci_restore.exists():
        dci = json.loads(dci_restore.read_bytes())
        assert dci['status'] == 'restored_RF_OFF'
        # The outer XER transaction independently restores this verifier to the baseline snapshot.
        additions['ue'].update({name: digest for name, digest in dci['files'].items()
                                if name != 'scripts/ul_mcs_table_guard.py'})
    tdd_sha = 'f437b44016d2769e80e2016b4951ae777be61d5a0f85b77347135904d5198718'
    for role, root in roots.items():
        for path, digest in {**additions[role], 'scripts/nr_tdd_profile.py': tdd_sha}.items():
            name = root + '/' + path
            assert file_shas[role].setdefault(name, digest) == digest, f'Conflicting rollback proof for {name}'
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = {role: pool.submit(read_back, role, paths) for role, paths in file_shas.items()}
        observations = {role: reply.result() for role, reply in rows.items()}
    workspace_tdd = hashlib.sha256((HERE.parent / 'nr_tdd_profile.py').read_bytes()).hexdigest() == tdd_sha
    passed = workspace_tdd and all(not row['mismatches'] and not row['radio_supervisors'] and
                                   all(row['processes_absent'].values()) and row['default_tcp_congestion'] == 'cubic'
                                   for row in observations.values())
    report = {'checked_utc': datetime.now(timezone.utc).isoformat(), 'profile': baseline['profile'],
              'profile_sha256': baseline['profile_sha256'], 'hosts': observations, 'workspace_tdd_restored': workspace_tdd,
              'passed': passed, 'scope': 'File identity and stopped processes after the bounded experiment'}
    encoded = json.dumps(report, indent=2) + '\n'
    (HERE / 'restoration-verified.json').write_text(encoded, encoding='utf-8')
    print(encoded, end='')
    sys.exit(0 if passed else 1)
