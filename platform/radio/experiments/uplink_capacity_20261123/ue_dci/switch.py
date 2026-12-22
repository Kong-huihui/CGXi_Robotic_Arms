"""Verify, install, or restore the isolated UE DCI build on an idle UE."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time


ROOT = Path('/home/kong/fix_oran/hardware_migration_20261113')
SOURCE_REL = 'openair2/NR_UE_PHY_INTERFACE/NR_IF_Module.c'
SOURCE = 'ran/' + SOURCE_REL
MAIN = 'ran/build-dpdkrf/nr-uesoftmodem'
PRACH = 'scripts/ue_prach_linear_amp.py'
FO = 'scripts/ue_fo_phase_continuous.py'
LLR = 'scripts/private_llr_runtime.py'
FO_REGISTRY = 'configs/ue-fo-phase-continuous-registry.json'
LEGACY_FO_PRACH_SHA = '1ef2394e237ec93d286e0092bae72d885b9410d6565afc6ea9397dd3b80715ba'
AFTER_SOURCE_SHA = 'd83a14ba0ed277a3da5384322e01a7a17204e515c969fd0a8b6b1bf231f29531'
PATCH_SHA = 'fef0bb8a35371eeaaff2f851e5d31b7cbbe556ff030e750597ce0ec554074822'
RAN_HEAD = '5d592b3fb3c46ab53d5ee45b32a034b769777886'
SOURCE_INDEX_BLOB = '5991304f9e95676fb645ea28828d23a2e99893b9'

HELPERS = {
    PRACH: 'db2d9defa31814fbcffa34ceb80a0ace6a2c2d6c048e07817be7be1c892f9b60',
    FO: '32cb44c9f5cca12c18dcdd7e4ad6c9e8aa91fe25befb137172fa41c169f9f28f',
    LLR: 'add0284c8e8b4120de8f14a3ca141f8ecd139aaedb2ff66f77d97db84a5cde50',
    'scripts/ul_mcs_table_guard.py': 'a83af18d615f9cf22b74629949eb51af0180a84ea76db6d32436df6e17063777',
    'scripts/ue_tx_observer.py': '4d33b149118df1793304fce62c26ba24955124cd995be86ef1a24f469bd8cf16',
}
REGISTRIES = {
    'configs/private-llr-registry.json': '0c939b47ecd049b16417c396e69d43f6df35d9a76e1bfc929aef46f8e83ad0b6',
    FO_REGISTRY: '674ae9e94c05f63ac2cb1361b85d20915af001538261351c62aacaf142238826',
    'configs/ue-prach-linear-amp-registry.json': '48e1a796d1ed7d37f36311baa514a767264eb4206eba3a4f4c9b1b56771d52b1',
    'configs/ue-sync-iq-gain2-registry.json': '9e79667ad463b07e389af27ee89bb44a7730237c9f96dcb1b24cdec37fc2bfed',
    'configs/ue-sync-iq-gain4-registry.json': '3a90e6f898fc277675e00abbe8f39ee8925a5aa4edaf00207f08020b1dace278',
}
BASELINE = {
    **REGISTRIES,
    **HELPERS,
    SOURCE: 'a4f6e4f7b062b2bb224f3f99a038b938aee98a7adeeb2b90dd379c1c78071509',
    MAIN: 'ee64cf51af3c9f515ab1385e96687b0a387b50e1cd5b44a726a67a401545febe',
}
UNCHANGED = (
    'scripts/radio_session.py', 'scripts/ue_sync_iq_gain.py',
    'scripts/verify_ue_control.py', 'scripts/nr_tdd_profile.py',
    'ran/openair2/LAYER2/NR_MAC_UE/nr_ue_procedures.c',
)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def read_file(path, expected=None):
    require(path.resolve() == path and path.is_file(), f'Expected ordinary file: {path}')
    data = path.read_bytes()
    require(expected is None or sha(data) == expected, f'Unexpected SHA-256: {path}')
    return data


def read_meta(path):
    info = path.stat()
    return {'mode': stat.S_IMODE(info.st_mode), 'uid': info.st_uid, 'gid': info.st_gid,
            'mtime_ns': info.st_mtime_ns}


def identity(path):
    info = path.stat()
    return {'sha256': file_sha(path), 'bytes': info.st_size,
            'mode': info.st_mode & 0o777, 'mtime_ns': info.st_mtime_ns}


def check_idle():
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            comm = (proc / 'comm').read_text().strip()
            argv = (proc / 'cmdline').read_bytes().split(b'\0')
        except (FileNotFoundError, ProcessLookupError):
            continue
        require(comm not in {'nr-uesoftmodem', 'nr-softmodem', 'iperf3'}, 'UE radio or traffic is active')
        require(not any(Path(os.fsdecode(arg)).name == 'radio_session.py' for arg in argv if arg),
                'UE radio supervisor is active')


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path, data, metadata=None):
    fd, name = tempfile.mkstemp(prefix='.ulcap-ue-dci-', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            if metadata is not None:
                os.fchown(stream.fileno(), metadata['uid'], metadata['gid'])
                os.fchmod(stream.fileno(), metadata['mode'])
                os.utime(stream.fileno(), ns=(metadata['mtime_ns'], metadata['mtime_ns']))
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        sync_dir(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def git_state(root):
    repo = root / 'ran'

    def git(*args, allow_absent=False):
        result = subprocess.run(['git', '-c', f'safe.directory={repo}', '-C', str(repo), *args],
                                capture_output=True, text=True, timeout=15,
                                env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})
        require(result.returncode == 0 or (allow_absent and result.returncode == 1),
                f'Git read-only command failed: {args[0]}')
        return result.stdout.strip()

    head = git('rev-parse', 'HEAD')
    staged_source = git('ls-files', '--stage', '--', SOURCE_REL)
    require(head == RAN_HEAD, 'Unexpected active RAN commit')
    require(staged_source == f'100644 {SOURCE_INDEX_BLOB} 0\t{SOURCE_REL}', 'Unexpected staged UE interface source')
    index = Path(git('rev-parse', '--path-format=absolute', '--git-path', 'index'))
    return {'head': head, 'branch': git('symbolic-ref', '--quiet', 'HEAD', allow_absent=True),
            'index_sha256': file_sha(index), 'staged_source': staged_source}


def build_receipt(root, operation, receipt_sha):
    require(operation.parent == root / 'private' and operation.name.startswith('ulcap_ue_dci_'),
            'Expected the sealed UE build operation directory')
    receipt = json.loads(read_file(operation / 'built-manifest.json', receipt_sha))
    expected = {'schema': 1, 'status': 'isolated_built_not_installed', 'operation': str(operation),
                'active_main_sha256': BASELINE[MAIN], 'baseline_link_sha256': BASELINE[MAIN],
                'source_before_sha256': BASELINE[SOURCE], 'source_candidate_sha256': AFTER_SOURCE_SHA,
                'patch_sha256': PATCH_SHA, 'changed_archive_members': ['NR_IF_Module.c.o'],
                'protected_unchanged': True, 'rf_started': False, 'production_files_replaced': False,
                'candidate_path': str(operation / 'stage/nr-uesoftmodem')}
    require(all(receipt.get(key) == value for key, value in expected.items()), 'Invalid sealed build receipt')
    candidate_main = receipt['candidate_main_sha256']
    require(re.fullmatch('[0-9a-f]{64}', candidate_main) and candidate_main != BASELINE[MAIN],
            'Invalid candidate executable digest')
    protected = receipt['protected_inputs']
    require(all(protected[str(root / path)]['sha256'] == BASELINE[path] for path in (MAIN, SOURCE)),
            'Unexpected production input hashes in the build receipt')
    return receipt


def check_protected(root, receipt):
    exceptions = {root / MAIN, root / SOURCE}
    for name, metadata in receipt['protected_inputs'].items():
        path = Path(name)
        if path not in exceptions:
            require(identity(path) == metadata, f'Immutable build input changed: {path}')


def replace_digest(data, old, new, name):
    require(data.count(old.encode()) == 1, f'Expected one digest anchor in {name}')
    return data.replace(old.encode(), new.encode(), 1)


def make_bindings(root, originals, candidate_main):
    replacement = {
        name: replace_digest(originals[name], BASELINE[MAIN], candidate_main, name)
        for name in HELPERS
    }
    new_prach = sha(replacement[PRACH])
    replacement[FO] = replace_digest(replacement[FO], HELPERS[PRACH], new_prach, FO)
    replacement[LLR] = replace_digest(replacement[LLR], HELPERS[PRACH], new_prach, LLR)
    replacement[LLR] = replace_digest(replacement[LLR], HELPERS[FO], sha(replacement[FO]), LLR)
    for name, data in replacement.items():
        compile(data, name, 'exec')

    for name in REGISTRIES:
        before = json.loads(originals[name])
        main_path = str(root / MAIN)
        require(before['files'][main_path] == BASELINE[MAIN], f'Unexpected executable anchor in {name}')
        edited = replace_digest(originals[name], BASELINE[MAIN], candidate_main, name)
        before['files'][main_path] = candidate_main
        if name == FO_REGISTRY:
            old_prach = before['prach_helper_sha256']
            require(old_prach in (LEGACY_FO_PRACH_SHA, HELPERS[PRACH]), 'Unknown FO registry PRACH binding')
            edited = replace_digest(edited, old_prach, new_prach, name)
            before['prach_helper_sha256'] = new_prach
        require(json.loads(edited) == before, f'Unexpected registry edit in {name}')
        replacement[name] = edited
    return replacement


def get_candidate(root, operation, receipt, originals):
    candidate_main = receipt['candidate_main_sha256']
    return {**make_bindings(root, originals, candidate_main),
            SOURCE: read_file(operation / 'stage/source' / SOURCE_REL, AFTER_SOURCE_SHA),
            MAIN: read_file(operation / 'stage/nr-uesoftmodem', candidate_main)}


def describe(data):
    return {name: sha(value) for name, value in data.items()}


def observe_immutable(root):
    files = {name: sha(read_file(root / name)) for name in UNCHANGED}
    require(files[UNCHANGED[-1]] == '910b7ee6c166507a8ac4d18bf55d78bef109c2af4fde63dc3f9a8e31f6d5d205',
            'UE DCI procedure source differs from the reviewed version')
    return {'git': git_state(root), 'files': files}


def state_write(path, state):
    atomic_write(path, (json.dumps(state, indent=2) + '\n').encode())


def prepare(root, directory, receipt_sha, originals, candidate):
    original_meta = {name: read_meta(root / name) for name in BASELINE}
    now = time.time_ns()
    candidate_meta = {name: {**metadata, 'mtime_ns': max(now, (metadata['mtime_ns'] // 10**9 + 1) * 10**9)}
                      for name, metadata in original_meta.items()}
    state = {'schema': 1, 'phase': 'prepared', 'receipt_sha256': receipt_sha,
             'before': BASELINE, 'after': describe(candidate),
             'before_meta': original_meta, 'after_meta': candidate_meta}
    with tempfile.TemporaryDirectory(prefix='.ue-dci-switch-', dir=directory.parent) as temporary:
        staged = Path(temporary) / 'transaction'
        staged.mkdir(mode=0o700)
        for name, data in originals.items():
            backup = staged / 'original' / name
            backup.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(backup, data, original_meta[name])
        state_write(staged / 'state.json', state)
        os.replace(staged, directory)
        sync_dir(directory.parent)
    return state


def inspect(root, state, kinds):
    versions = {}
    for name in BASELINE:
        target = root / name
        require(target.resolve() == target and target.is_file(), f'Unexpected target type: {target}')
        digest = file_sha(target)
        metadata = read_meta(target)
        kind = next((candidate for candidate in kinds if digest == state[candidate][name]
                     and metadata == state[candidate + '_meta'][name]), None)
        require(kind is not None, f'Unexpected installed content or metadata: {name}')
        versions[name] = kind
    return versions


def apply_version(root, state, kind, files, versions):
    for name in BASELINE:
        if versions[name] != kind:
            target = root / name
            previous = versions[name]
            require(read_meta(target) == state[previous + '_meta'][name] and file_sha(target) == state[previous][name],
                    f'Target changed during transaction: {name}')
            atomic_write(target, files[name], state[kind + '_meta'][name])
    inspect(root, state, (kind,))


def switch(root, operation, receipt_sha, action, idle=check_idle):
    require(action in ('verify', 'install', 'restore'), 'Unrecognized transaction action')
    idle()
    receipt = build_receipt(root, operation, receipt_sha)
    check_protected(root, receipt)
    immutable = observe_immutable(root)
    directory = operation / 'switch'
    state_path = directory / 'state.json'
    require(directory.resolve() == directory, 'Symlinked transaction directory')
    if directory.exists():
        state = json.loads(read_file(state_path))
        require(state['schema'] == 1 and state['receipt_sha256'] == receipt_sha and state['before'] == BASELINE,
                'Saved transaction does not match the sealed build')
        require(state['phase'] in ('prepared', 'installed', 'restored'), 'Unrecognized saved transaction phase')
        originals = {name: read_file(directory / 'original' / name, digest) for name, digest in BASELINE.items()}
        require(all(read_meta(directory / 'original' / name) == state['before_meta'][name] for name in BASELINE),
                'Saved metadata no longer matches the rollback files')
        candidate = get_candidate(root, operation, receipt, originals)
        require(describe(candidate) == state['after'], 'Candidate differs from the original transaction')
    else:
        require(action != 'restore', 'No transaction to restore')
        originals = {name: read_file(root / name, digest) for name, digest in BASELINE.items()}
        for name in (MAIN, SOURCE):
            path = root / name
            require(identity(path) == receipt['protected_inputs'][str(path)], f'Build preimage metadata changed: {name}')
        candidate = get_candidate(root, operation, receipt, originals)
        if action == 'verify':
            idle()
            return {'status': 'verified_no_changes', 'receipt_sha256': receipt_sha,
                    'before': BASELINE, 'after': describe(candidate), 'main_sha256': BASELINE[MAIN],
                    'immutable': immutable, 'RF_started': False}
        state = prepare(root, directory, receipt_sha, originals, candidate)
    kind = 'after' if state['phase'] == 'installed' else 'before'
    if action == 'verify':
        require(state['phase'] != 'prepared', 'Interrupted transaction requires restore')
        inspect(root, state, (kind,))
    elif action == 'install':
        require(state['phase'] != 'prepared' or all(file_sha(root / name) == BASELINE[name] for name in BASELINE),
                'Restore the interrupted transaction before installing again')
        if state['phase'] != 'installed':
            versions = inspect(root, state, ('before',))
            idle()
            state['phase'] = 'prepared'
            state_write(state_path, state)
            try:
                apply_version(root, state, 'after', candidate, versions)
                idle()
                require(observe_immutable(root) == immutable, 'An independent file or Git index changed')
                check_protected(root, receipt)
                state['phase'] = 'installed'
                state_write(state_path, state)
            except BaseException:
                idle()
                apply_version(root, state, 'before', originals, inspect(root, state, ('before', 'after')))
                state['phase'] = 'restored'
                state_write(state_path, state)
                raise
        else:
            inspect(root, state, ('after',))
    else:
        versions = inspect(root, state, ('before', 'after'))
        idle()
        apply_version(root, state, 'before', originals, versions)
        state['phase'] = 'restored'
        state_write(state_path, state)

    idle()
    require(observe_immutable(root) == immutable, 'An independent file or Git index changed')
    check_protected(root, receipt)
    kind = 'after' if state['phase'] == 'installed' else 'before'
    return {'status': state['phase'] + '_RF_OFF', 'receipt_sha256': receipt_sha,
            'files': state[kind], 'main_sha256': state[kind][MAIN], 'immutable': immutable, 'RF_started': False}


def main():
    import fcntl

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['verify', 'install', 'restore'])
    parser.add_argument('--receipt-sha', required=True)
    args = parser.parse_args()
    require(re.fullmatch('[0-9a-f]{64}', args.receipt_sha), 'Invalid receipt SHA-256')
    os.umask(0o077)
    operation = Path(__file__).resolve().parent
    lock_path = ROOT / 'private/.ulcap_ue_dci_switch.lock'
    fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(switch(ROOT, operation, args.receipt_sha, args.action)))


if __name__ == '__main__':
    main()
