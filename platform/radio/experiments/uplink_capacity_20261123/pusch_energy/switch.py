"""Prepare, install, or restore the exact six-file gNB PUSCH energy build."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import time

from build_isolated import (
    ACTIVE_SHA, CANDIDATE_SOURCE_SHA, ROOT, SOURCE_SHA, identity, idle,
    require, sha,
)


OPERATION = ROOT / 'private/ulcap_pusch_energy_20261123'
BUILD_RECEIPT_SHA = '4de5c4181b6133311a301e3a8fce15be671b3ea4a0b734a3e49fcac21c25df69'
MAIN = 'ran/build-dpdkrf/nr-softmodem'
SOURCE = 'ran/openair1/PHY/NR_TRANSPORT/nr_ulsch_demodulation.c'
RLC_STAGE = 'candidates/rlc-poll-highest-v2-ul-dci-budget01/state.json'
RLC_SOURCE = 'c7e79155c61ef553df607765331eea2de2ba0dc13ea71732838fcef20a82e8e4'
RLC_STATE_SHA = '9b70c2105af5d7549d90fcb9f2ddc039a091abdf2694f7d11e854c7bd41d395c'
HELPERS = {
    'scripts/gnb_ul_outcome_diag.py': '5d985aface2338d6aebe035cfe091c6cf57b5cc8d0f3a4e6eaa2208117319d1a',
    'scripts/verify_gnb_rx_burst.py': '99d0b1ff9d7c9c9eae88d91567a2d02f3cbea44cbbe6b608d565868ccd54aa1a',
    'scripts/ul_mcs_table_guard.py': '9ab8cc8a204dc2e5d3d49676897f3ea2d30aa8f1ee2fa784232e5b9e879356ef',
}
BEFORE_SHA = {MAIN: ACTIVE_SHA, SOURCE: SOURCE_SHA, **HELPERS, RLC_STAGE: RLC_STATE_SHA}


def plain(path):
    require(path.is_file() and path.resolve() == path and not path.is_symlink(),
            f'Expected regular file at {path}')
    return path


def sync_directory(path):
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def atomic_copy(src, dst, metadata):
    """Replace one file in its own directory and persist the rename."""
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dst.parent, prefix='.' + dst.name + '.pusch-', delete=False) as out:
            tmp = Path(out.name)
            with plain(src).open('rb') as inp:
                shutil.copyfileobj(inp, out)
            out.flush()
            os.fchown(out.fileno(), metadata['uid'], metadata['gid'])
            os.fchmod(out.fileno(), metadata['mode'])
            if 'mtime_ns' in metadata:
                os.utime(out.fileno(), ns=(metadata['mtime_ns'], metadata['mtime_ns']))
            os.fsync(out.fileno())
        os.replace(tmp, dst)
        sync_directory(dst.parent)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def write_json(path, data):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.' + path.name + '.', delete=False) as out:
            tmp = Path(out.name)
            json.dump(data, out, indent=2)
            out.write('\n')
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
        sync_directory(path.parent)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def read_build(operation):
    path = plain(operation / 'built-manifest.json')
    require(sha(path) == BUILD_RECEIPT_SHA, 'Reviewed build receipt SHA mismatch')
    build = json.loads(path.read_bytes())
    checks = {
        'operation': str(operation),
        'status': 'isolated_built_not_installed',
        'active_main_sha256': ACTIVE_SHA,
        'baseline_link_sha256': ACTIVE_SHA,
        'source_before_sha256': SOURCE_SHA,
        'source_candidate_sha256': CANDIDATE_SOURCE_SHA,
        'production_files_replaced': False,
        'rf_started': False,
        'protected_unchanged': True,
        'changed_archive_members': ['nr_ulsch_demodulation.c.o'],
        'candidate_path': str(operation / 'stage/nr-softmodem'),
    }
    require(all(build[k] == v for k, v in checks.items()), 'Build receipt does not match reviewed operation')
    return build


def prepare(operation, build):
    tx = operation / 'transaction'
    require(not tx.exists(), 'Existing transaction directory; inspect before retrying prepare')
    candidate_sha = build['candidate_main_sha256']
    for rel, digest in BEFORE_SHA.items():
        require(sha(plain(ROOT / rel)) == digest, 'Current preimage SHA differs: ' + rel)
    candidate = plain(operation / 'stage/nr-softmodem')
    patched_source = plain(operation / 'stage/nr_ulsch_demodulation.c')
    require(sha(candidate) == candidate_sha and sha(patched_source) == CANDIDATE_SOURCE_SHA,
            'Staged binary or source differs from build receipt')
    candidate_texts = {}
    for rel in HELPERS:
        data = (ROOT / rel).read_bytes()
        require(data.count(ACTIVE_SHA.encode()) == 1, 'Expected one existing gNB main binding in ' + rel)
        data = data.replace(ACTIVE_SHA.encode(), candidate_sha.encode())
        compile(data, str(ROOT / rel), 'exec')
        candidate_texts[rel] = data
    rlc = json.loads((ROOT / RLC_STAGE).read_bytes())
    require(rlc['phase'] == 'complete' and rlc['stage'] == str((ROOT / RLC_STAGE).parent)
            and rlc['source_sha256'] == RLC_SOURCE and rlc['rf_restart_forbidden'] is False,
            'RLC stage differs from reviewed active stage')
    require(rlc['main_sha256'] == rlc['current'][str(ROOT / MAIN)]['sha256'] == ACTIVE_SHA,
            'RLC state does not bind the active gNB')
    rlc.update(main_sha256=candidate_sha, phy_energy_build_receipt=str(operation / 'built-manifest.json'),
               phy_energy_build_receipt_sha256=BUILD_RECEIPT_SHA)
    rlc['current'][str(ROOT / MAIN)]['sha256'] = candidate_sha
    candidate_texts[RLC_STAGE] = (json.dumps(rlc, indent=2) + '\n').encode()

    tx.mkdir(mode=0o700)
    plan = {'schema': 1, 'operation': str(operation), 'build_receipt_sha256': BUILD_RECEIPT_SHA,
            'files': {}, 'candidate_main_sha256': candidate_sha}
    for rel, digest in BEFORE_SHA.items():
        original = ROOT / rel
        st = original.stat()
        backup = tx / 'before' / rel
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, backup)
        require(sha(backup) == digest and sha(original) == digest, 'Preimage changed during prepare: ' + rel)
        asset = {MAIN: candidate, SOURCE: patched_source}.get(rel)
        if asset is None:
            asset = tx / 'after' / rel
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.write_bytes(candidate_texts[rel])
        plan['files'][rel] = {'before': digest, 'after': sha(asset), 'asset': str(asset),
                              'mode': stat.S_IMODE(st.st_mode), 'uid': st.st_uid, 'gid': st.st_gid,
                              'mtime_ns': st.st_mtime_ns}
    write_json(tx / 'plan.json', plan)
    print(json.dumps({'status': 'prepared_RF_OFF', 'plan_sha256': sha(tx / 'plan.json'),
                      'candidate_main_sha256': candidate_sha, 'files': plan['files']}))


def read_plan(operation, build, plan_sha):
    tx = operation / 'transaction'
    path = plain(tx / 'plan.json')
    require(sha(path) == plan_sha, 'Reviewed transaction plan SHA mismatch')
    plan = json.loads(path.read_bytes())
    require(plan['operation'] == str(operation) and plan['build_receipt_sha256'] == BUILD_RECEIPT_SHA
            and plan['candidate_main_sha256'] == build['candidate_main_sha256'], 'Plan and build provenance differ')
    files = plan['files']
    require({rel: row['before'] for rel, row in files.items()} == BEFORE_SHA, 'Unexpected transaction targets')
    require(files[MAIN]['after'] == plan['candidate_main_sha256'] and files[SOURCE]['after'] == CANDIDATE_SOURCE_SHA,
            'Plan does not install the built executable and verified source')
    for rel, row in files.items():
        asset = plain(Path(row['asset']))
        require(asset.is_relative_to(operation) and sha(asset) == row['after'], 'Candidate SHA differs: ' + rel)
        require(sha(plain(tx / 'before' / rel)) == row['before'], 'Backup SHA differs: ' + rel)
    return tx, plan


def restore_files(tx, files):
    for rel, row in files.items():
        require(sha(plain(ROOT / rel)) in {row['before'], row['after']}, 'Unrelated live change: ' + rel)
    for rel, row in reversed(list(files.items())):
        target = ROOT / rel
        if sha(target) != row['before']:
            atomic_copy(tx / 'before' / rel, target, row)
    require(all(sha(ROOT / rel) == row['before'] for rel, row in files.items()), 'Restore hash readback failed')


def execute(operation, build, action, plan_sha):
    tx, plan = read_plan(operation, build, plan_sha)
    files = plan['files']
    journal = tx / 'status.json'
    state = {'plan_sha256': plan_sha, 'candidate_main_sha256': plan['candidate_main_sha256'],
             'rf_started_by_switch': False, 'started_unix': time.time()}
    if action == 'restore':
        require(journal.exists(), 'No began-installation journal')
        previous = json.loads(journal.read_bytes())
        require(previous['plan_sha256'] == plan_sha, 'Journal and plan differ')
        idle()
        restore_files(tx, files)
        state['status'] = 'restored_RF_OFF'
    else:
        require(not journal.exists(), 'Installation journal already exists; use restore')
        for rel, row in files.items():
            target = plain(ROOT / rel)
            properties = identity(target)
            st = target.stat()
            require(all(properties[k] == row[k] for k in ('mode', 'mtime_ns'))
                    and properties['sha256'] == row['before']
                    and (st.st_uid, st.st_gid) == (row['uid'], row['gid']), 'Live preimage changed: ' + rel)
        for name, metadata in build['protected_inputs'].items():
            require(Path(name).is_file() and identity(Path(name)) == metadata, 'Build input changed: ' + name)
        idle()
        state['status'] = 'installing_RF_OFF'
        write_json(journal, state)
        try:
            for rel, row in files.items():
                metadata = {k: v for k, v in row.items() if k != 'mtime_ns'} if rel.endswith('.py') else row
                atomic_copy(Path(row['asset']), ROOT / rel, metadata)
            require(all(sha(ROOT / rel) == row['after'] for rel, row in files.items()), 'Installation hash readback failed')
            idle()
            state['status'] = 'installed_RF_OFF'
        except BaseException:
            idle()
            restore_files(tx, files)
            state['status'] = 'failed_restored_RF_OFF'
            write_json(journal, state)
            raise
    state['finished_unix'] = time.time()
    state['verified_file_shas'] = {rel: sha(ROOT / rel) for rel in files}
    write_json(journal, state)
    print(json.dumps(state))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'install', 'restore'))
    parser.add_argument('--plan-sha')
    args = parser.parse_args()
    operation = Path(__file__).resolve().parent
    require(operation == OPERATION and os.geteuid() == 0, 'Use the pinned gNB operation directory as root')
    require((args.action == 'prepare') == (args.plan_sha is None), 'Install and restore require the reviewed plan SHA')
    os.umask(0o077)
    with (operation / 'switch.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        build = read_build(operation)
        idle()
        if args.action == 'prepare':
            prepare(operation, build)
        else:
            execute(operation, build, args.action, args.plan_sha)


if __name__ == '__main__':
    main()
