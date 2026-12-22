"""Install or restore the UE-only fine TX trial while both radios are idle."""

import argparse
import json
from pathlib import Path
import shlex
import sys

from ue_transaction import ADAPTER, HEADER, LAUNCHER, MAIN, OBSERVER, SOURCE, sha


HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[1]
UE_ROOT = '/home/kong/fix_oran/hardware_migration_20261113'
EXPECTED_MAIN = 'ee64cf51af3c9f515ab1385e96687b0a387b50e1cd5b44a726a67a401545febe'
OLD_ARTIFACT = WORKSPACE/'audit_resync_20261114/timing/ul50_20261119/tx_fine/build-result.json'


def settings(action):
    snapshot = json.loads((HERE.parent/'baseline-snapshot.json').read_bytes())
    if snapshot['profile'] != 'so101_targeted_twoal8':
        raise ValueError('Unexpected pre-test robot profile')
    files = snapshot['hosts']['ue']['files']
    build = json.loads(OLD_ARTIFACT.read_bytes())
    if not build['production_unchanged'] or not build['baseline_relink_exact']:
        raise ValueError('Prior adapter provenance did not verify')
    baseline = {path:files[f'{UE_ROOT}/{path}']['sha256'] for path in (ADAPTER, MAIN, LAUNCHER, OBSERVER)}
    if baseline[MAIN] != EXPECTED_MAIN or baseline[ADAPTER] != build['protected'][f'{UE_ROOT}/{ADAPTER}']:
        raise ValueError('The prior adapter trial does not match the current baseline')
    baseline[SOURCE] = build['protected'][f'{UE_ROOT}/{SOURCE}']
    baseline[HEADER] = build['protected'][f'{UE_ROOT}/{HEADER}']
    if baseline[HEADER] != build['header_sha256']:
        raise ValueError('Unexpected header change in the fine TX build')
    return {'root':UE_ROOT, 'baseline':baseline, 'action':action,
            'trial':{ADAPTER:build['adapter_sha256'], SOURCE:build['source_sha256']}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['show-plan','install','restore'])
    args = parser.parse_args()
    config = settings(args.action)
    if args.action == 'show-plan':
        print(json.dumps(config, indent=2))
        return
    sys.path.insert(0, str(WORKSPACE))
    from remote_ops import run

    probe = "for name in nr-softmodem nr-uesoftmodem iperf3; do if pgrep -x \"$name\" >/dev/null; then exit 3; fi; done"
    gnb = run('gnb', probe, 15)
    if gnb.get('exit') != 0:
        raise RuntimeError('Could not establish idle gNB state')
    program = (HERE/'ue_transaction.py').read_text(encoding='utf-8')
    compile(program, 'ue_transaction.py', 'exec')
    command = 'sudo -n python3 -c '+shlex.quote(program)+' '+shlex.quote(json.dumps(config))
    result = run('ue', command, 60)
    if result.get('exit') != 0:
        raise RuntimeError(f"UE TX switch failed: {result.get('stderr', '')[-1400:]}")
    data = json.loads(result['stdout'])
    if data['main_sha256'] != EXPECTED_MAIN:
        raise ValueError('Unexpected main executable in remote receipt')
    data['transaction_helper_sha256'] = sha(program.encode())
    receipt = HERE/(args.action+'.json')
    receipt.write_text(json.dumps(data, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(data))


if __name__ == '__main__':
    main()
