"""Build or switch the reviewed UE DCI implementation while the test radios are idle."""

import argparse
import hashlib
import json
from pathlib import Path
import shlex
import sys


HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[1]
sys.path.insert(0, str(WORKSPACE))
from remote_ops import connect, run


OPERATION = '/home/kong/fix_oran/hardware_migration_20261113/private/ulcap_ue_dci_20261123'
PREIMAGE = WORKSPACE / 'private_snapshots/ulcap_ue_dci_20261123/NR_IF_Module.c'
IDLE = 'for name in nr-softmodem nr-uesoftmodem iperf3; do if pgrep -x "$name" >/dev/null; then exit 3; fi; done'


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('build', 'install', 'verify', 'restore'))
    args = parser.parse_args()
    require(run('gnb', IDLE, 20).get('exit') == 0, 'gNB is active or unreachable')
    client = connect('ue')
    try:
        def run_raw(command, timeout=45, checked=True):
            _, out, err = client.exec_command(command, timeout=timeout)
            data = out.read()
            error = err.read().decode('utf-8', errors='replace')
            code = out.channel.recv_exit_status()
            if checked:
                require(code == 0, error[-1800:] or f'UE operation exited {code}')
            return code, data, error

        def command(argv, timeout=45, checked=True):
            return run_raw(shlex.join(argv), timeout, checked)

        def upload_initial(session, path):
            with session.open(OPERATION + '/' + path.name, 'wxb') as target:
                target.write(path.read_bytes())
            session.chmod(OPERATION + '/' + path.name, 0o600)

        run_raw(IDLE)
        receipt_path = HERE / 'built-manifest.json'
        if args.action == 'build':
            from build_isolated import PATCH_SHA, SOURCE_SHA, sha
            patch = HERE / 'preserve-dl-dci-widths.patch'
            require(sha(PREIMAGE) == SOURCE_SHA and sha(patch) == PATCH_SHA, 'Local reviewed preimage or patch changed')
            command(['mkdir', '-m', '700', OPERATION])
            with client.open_sftp() as sftp:
                for path in (HERE / 'build_isolated.py', patch, PREIMAGE):
                    upload_initial(sftp, path)
            code, summary, error = command(['sudo', '-n', 'python3', OPERATION + '/build_isolated.py'], 250, checked=False)
            _, raw, _ = command(['sudo', '-n', 'cat', OPERATION + '/built-manifest.json'], 45, checked=False)
            if raw:
                receipt_path.write_bytes(raw)
            require(code == 0, error[-1800:] or f'UE isolated build exited {code}')
            print(summary.decode('utf-8').strip())
        else:
            receipt = receipt_path.read_bytes()
            require(json.loads(receipt)['status'] == 'isolated_built_not_installed', 'Missing verified UE build')
            receipt_sha = hashlib.sha256(receipt).hexdigest()
            local_script = HERE / 'switch.py'
            with client.open_sftp() as sftp:
                try:
                    remote_script = sftp.open(OPERATION + '/switch.py', 'rb')
                except FileNotFoundError:
                    require(args.action == 'install', 'No UE transaction exists')
                    upload_initial(sftp, local_script)
                else:
                    with remote_script:
                        require(remote_script.read() == local_script.read_bytes(), 'Remote transaction script differs')
            _, data, _ = command(['sudo', '-n', 'python3', OPERATION + '/switch.py', args.action,
                                   '--receipt-sha', receipt_sha], 90)
            json.loads(data)
            (HERE / ('transaction-' + args.action + '.json')).write_bytes(data)
            print(data.decode('utf-8').strip())
    finally:
        client.close()


if __name__ == '__main__':
    main()
