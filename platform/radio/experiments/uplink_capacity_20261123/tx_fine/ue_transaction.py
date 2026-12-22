"""Switch the four verified UE files together between baseline and TX trial."""

import hashlib
import json
import os
from pathlib import Path
import tempfile
import sys


ADAPTER = 'ran/build-dpdkrf/liboai_dpdkrfdevif.so'
SOURCE = 'ran/radio/DPDKRF/dpdkrf_oai.c'
HEADER = 'ran/radio/DPDKRF/ue_tx_observer.h'
MAIN = 'ran/build-dpdkrf/nr-uesoftmodem'
LAUNCHER = 'scripts/radio_session.py'
OBSERVER = 'scripts/ue_tx_observer.py'
MUTABLE = (ADAPTER, SOURCE, LAUNCHER, OBSERVER)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def replace_once(data, before, after):
    if data.count(before) != 1:
        raise ValueError(f'Expected exactly one {before!r} anchor')
    return data.replace(before, after, 1)


def make_helpers(launcher, observer, baseline, trial):
    launcher = replace_once(launcher, b'choices=[4,8,16]', b'choices=[4,8,12,14,16]')
    for name in (ADAPTER, SOURCE):
        observer = replace_once(observer, baseline[name].encode(), trial[name].encode())
    observer = replace_once(observer, b"('4','8','16')", b"('4','8','12','14','16')")
    observer = replace_once(observer, b'UE-TX-linear-factor-v2', b'UE-TX-linear-factor-v3')
    for name, data in ((LAUNCHER, launcher), (OBSERVER, observer)):
        compile(data, name, 'exec')
    if observer.count(baseline[MAIN].encode()) != 1 or observer.count(baseline[HEADER].encode()) != 1:
        raise ValueError('The current main executable and header must stay pinned in the observer')
    return {LAUNCHER:launcher, OBSERVER:observer}


def check_idle():
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit():
            continue
        try:
            name = (proc/'comm').read_text().strip()
            argv = (proc/'cmdline').read_bytes().split(b'\0')
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        if name in ('nr-softmodem', 'nr-uesoftmodem', 'iperf3') or any(
            arg.endswith(b'/scripts/radio_session.py') or arg == b'radio_session.py' for arg in argv
        ):
            raise RuntimeError('UE radio supervisor or traffic generator is active')


def read_file(path):
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f'Refusing missing, special, or symlinked path {path}')
    return path.read_bytes()


def checked(path, digest):
    data = read_file(path)
    if sha(data) != digest:
        raise ValueError(f'File differs from the reviewed version: {path}')
    return data


def replace_file(path, data, reference):
    fd, name = tempfile.mkstemp(prefix='.ulcap-tx-', dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chown(tmp, reference.st_uid, reference.st_gid)
        os.chmod(tmp, reference.st_mode & 0o777)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def switch(settings, idle=check_idle):
    root = Path(settings['root'])
    transaction = root/'private/ulcap_tx_fine_20261123'
    old_stage = root/'private/ue-tx-fine-20261119/stage03'
    baseline = settings['baseline']
    trial = settings['trial']
    action = settings['action']
    if action not in ('install', 'restore'):
        raise ValueError('Unknown transaction action')
    idle()
    checked(root/MAIN, baseline[MAIN])
    checked(root/HEADER, baseline[HEADER])
    if transaction.resolve() != transaction:
        raise ValueError('Symlinked transaction directory')
    state_path = transaction/'state.json'
    backup = transaction/'original'

    if action == 'install' and not state_path.exists():
        originals = {name:checked(root/name, baseline[name]) for name in MUTABLE}
        replacement = {
            ADAPTER:checked(old_stage/Path(ADAPTER).name, trial[ADAPTER]),
            SOURCE:checked(old_stage/Path(SOURCE).name, trial[SOURCE]),
            **make_helpers(originals[LAUNCHER], originals[OBSERVER], baseline, trial),
        }
        transaction.mkdir(mode=0o700, exist_ok=False)
        backup.mkdir(mode=0o700)
        for name, data in originals.items():
            (backup/Path(name).name).write_bytes(data)
        state = {'phase':'prepared', 'original_files':{name:baseline[name] for name in MUTABLE},
                 'trial_files':{name:sha(data) for name, data in replacement.items()}}
        state_path.write_text(json.dumps(state, indent=2)+'\n')
    else:
        state = json.loads(read_file(state_path))
        if state['original_files'] != {name:baseline[name] for name in MUTABLE}:
            raise ValueError('Saved original does not match the current snapshot')
        originals = {name:checked(backup/Path(name).name, baseline[name]) for name in MUTABLE}
        if action == 'install':
            if state['phase'] != 'restored':
                raise ValueError('Restore the previous attempt before installing again')
            replacement = {
                ADAPTER:checked(old_stage/Path(ADAPTER).name, trial[ADAPTER]),
                SOURCE:checked(old_stage/Path(SOURCE).name, trial[SOURCE]),
                **make_helpers(originals[LAUNCHER], originals[OBSERVER], baseline, trial),
            }
            if state['trial_files'] != {name:sha(data) for name, data in replacement.items()}:
                raise ValueError('Rebuilt candidate differs from the original transaction')
        elif state['phase'] not in ('prepared', 'installed', 'restored'):
            raise ValueError('Unrecognized transaction phase')
        else:
            replacement = originals

    for name in MUTABLE:
        actual = sha(read_file(root/name))
        allowed = {baseline[name]}
        if action == 'restore':
            allowed.add(state['trial_files'][name])
        if actual not in allowed:
            raise ValueError(f'Refusing to overwrite unexpected bytes in {name}')

    def write_state(phase):
        state['phase'] = phase
        replace_file(state_path, (json.dumps(state, indent=2)+'\n').encode(), state_path.stat())

    idle()
    write_state('prepared')
    try:
        for name, data in replacement.items():
            target = root/name
            if sha(read_file(target)) != sha(data):
                replace_file(target, data, target.stat())
        checked(root/MAIN, baseline[MAIN])
        checked(root/HEADER, baseline[HEADER])
        hashes = {name:sha(read_file(root/name)) for name in MUTABLE}
        expected = state['trial_files' if action == 'install' else 'original_files']
        if hashes != expected:
            raise ValueError('The complete written file set failed readback')
        write_state('installed' if action == 'install' else 'restored')
    except BaseException:
        if action == 'install':
            idle()
            for name, data in originals.items():
                target = root/name
                observed = sha(read_file(target))
                if observed not in (baseline[name], state['trial_files'][name]):
                    raise ValueError(f'Unrecognized content during rollback: {name}')
                if observed != baseline[name]:
                    replace_file(target, data, target.stat())
            write_state('restored')
        raise
    return {'phase':state['phase'], 'files':hashes, 'main_sha256':baseline[MAIN],
            'header_sha256':baseline[HEADER], 'factors':[4,8,12,14,16] if action == 'install' else [4,8,16]}


if __name__ == '__main__':
    import fcntl

    settings = json.loads(sys.argv[1])
    lock_path = Path(settings['root'])/'private/.ulcap_tx_fine_20261123.lock'
    fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(switch(settings)))
