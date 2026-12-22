"""Install or restore two bounded TDD trial names on the idle radio hosts."""

import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile


WORKSPACE = Path(__file__).resolve().parent.parent
HELPER = 'scripts/nr_tdd_profile.py'
LAUNCHER = 'scripts/radio_session.py'
HELPER_SHA = 'f437b44016d2769e80e2016b4951ae777be61d5a0f85b77347135904d5198718'
UE_LAUNCHER_SHA = {
    'current': '1a6002e88f7425a5ff7a7c9da23fc51408112601e9a433738c8ca9dc8e6bc62d',
    'tx-fine': 'a3043f1e7689fe7fefbaaf703cc09d3625fd7cfabaa0848a27652b3e80cecae0',
}
HOST_ROOT = {
    'gnb': '/home/yuzhuo/fix_oran/hardware_migration_20261113',
    'ue': '/home/kong/fix_oran/hardware_migration_20261113',
}


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def transformed(relative_path, raw, restore=False):
    if relative_path.endswith('nr_tdd_profile.py'):
        changes = (
            (b"'dl5ul4':(5,4),'dl3ul6'", b"'dl5ul4':(5,4),'dl4ul5':(4,5),'dl5ul4s10':(5,4),'dl3ul6'"),
            (b"{'dl3ul6s10':(10,0),'dl3ul6s4':(4,6)}", b"{'dl3ul6s10':(10,0),'dl3ul6s4':(4,6),'dl5ul4s10':(10,0)}"),
        )
    else:
        require(relative_path.endswith('radio_session.py'), 'Unexpected TDD trial target')
        choices = b"choices=['dl7ul2','dl5ul4','dl3ul6','dl3ul6s10','dl3ul6s4']"
        changes = ((choices, choices[:-1] + b",'dl4ul5','dl5ul4s10']"),)
    for before, after in changes:
        if restore:
            before, after = after, before
        require(raw.count(before) == 1, 'Missing or duplicate TDD insertion point: ' + relative_path)
        raw = raw.replace(before, after)
    compile(raw, relative_path, 'exec')
    return raw


def atomic_write(path, data, metadata=None):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.' + path.name + '.tdd-', delete=False) as out:
            temporary = Path(out.name)
            out.write(data)
            out.flush()
            if metadata is not None:
                os.fchown(out.fileno(), metadata['uid'], metadata['gid'])
                os.fchmod(out.fileno(), metadata['mode'])
                if metadata.get('mtime_ns') is not None:
                    os.utime(out.fileno(), ns=(metadata['mtime_ns'], metadata['mtime_ns']))
            os.fsync(out.fileno())
        os.replace(temporary, path)
        if metadata is not None:
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def host_action(settings):
    import fcntl

    def idle():
        for proc in Path('/proc').glob('[0-9]*'):
            try:
                name = (proc / 'comm').read_text().strip()
                argv = (proc / 'cmdline').read_bytes().split(b'\0')
            except (FileNotFoundError, ProcessLookupError):
                continue
            require(name not in {'nr-softmodem', 'nr-uesoftmodem', 'iperf3'}, 'Radio or throughput process active')
            require(not any(Path(os.fsdecode(item)).name == 'radio_session.py' for item in argv if item),
                    'Radio supervisor active')

    def read(path):
        require(path.resolve() == path and path.is_file() and not path.is_symlink(), f'Unexpected file: {path}')
        return path.read_bytes()

    root = Path(settings['root'])
    stage = root / 'private' / settings['stage']
    expected = settings['before_sha256']
    action = settings['action']
    require(set(expected) in ({'scripts/nr_tdd_profile.py'},
                              {'scripts/nr_tdd_profile.py', 'scripts/radio_session.py'}), 'Unexpected trial target')
    require(root.resolve() == root and stage.resolve() == stage and os.geteuid() == 0, 'Unexpected host root or user')
    idle()
    if action == 'preflight':
        targets = {rel: read(root / rel) for rel in expected}
        require(all(sha256(raw) == expected[rel] for rel, raw in targets.items()), 'Trial base source SHA differs')
        return {'status': 'preflight', 'before_sha256': expected,
                'after_sha256': {rel: sha256(transformed(rel, raw)) for rel, raw in targets.items()}}

    os.umask(0o077)
    if action == 'install':
        stage.mkdir(mode=0o700, exist_ok=False)
    elif not (stage / 'plan.json').exists():
        require(action in {'verify-restore', 'restore'}, 'No saved TDD transaction to reinstall')
        hashes = {rel: sha256(read(root / rel)) for rel in expected}
        require(hashes == expected, 'Missing recovery plan while live source differs from preimages')
        return {'status': 'already_at_reviewed_preimage', 'sha256': hashes}
    with (stage / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        plan_path = stage / 'plan.json'
        if action == 'install':
            rows = {}
            for rel in expected:
                current = root / rel
                raw = read(current)
                require(sha256(raw) == expected[rel], 'Live source differs after preflight: ' + rel)
                after = transformed(rel, raw)
                require(sha256(after) == settings['after_sha256'][rel], 'Candidate differs after preflight: ' + rel)
                backup = stage / ('before-' + current.name)
                with backup.open('xb') as out:
                    out.write(raw)
                    out.flush()
                    os.fsync(out.fileno())
                stat = current.stat()
                rows[rel] = {'before': expected[rel], 'after': sha256(after), 'uid': stat.st_uid,
                             'gid': stat.st_gid, 'mode': stat.st_mode & 0o777, 'mtime_ns': stat.st_mtime_ns}
            atomic_write(plan_path, (json.dumps(rows, indent=2) + '\n').encode(),
                         {'uid': 0, 'gid': 0, 'mode': 0o600})
        else:
            rows = json.loads(read(plan_path))
        require({rel: row['before'] for rel, row in rows.items()} == expected, 'Plan does not match reviewed preimages')
        originals = {rel: read(stage / ('before-' + Path(rel).name)) for rel in rows}
        trials = {rel: transformed(rel, raw) for rel, raw in originals.items()}
        for rel, row in rows.items():
            require(sha256(originals[rel]) == row['before'] and sha256(trials[rel]) == row['after'],
                    'Saved original or generated candidate differs: ' + rel)
            permitted = {row['before']} if action in {'verify-reinstall', 'reinstall'} else {row['before'], row['after']}
            require(sha256(read(root / rel)) in permitted, 'Unexpected live source change: ' + rel)
        if action == 'verify-restore':
            return {'status': 'restorable'}
        if action == 'verify-reinstall':
            return {'status': 'reinstallable', 'after_sha256': {rel: row['after'] for rel, row in rows.items()}}
        if action == 'reinstall':
            require(settings['after_sha256'] == {rel: row['after'] for rel, row in rows.items()},
                    'Candidate differs from the reinstall preflight')

        def switch_to(files, phase):
            idle()
            for rel, raw in files.items():
                target = root / rel
                require(sha256(read(target)) in {rows[rel]['before'], rows[rel]['after']}, 'Unexpected change: ' + rel)
                if sha256(read(target)) != rows[rel][phase]:
                    atomic_write(target, raw, rows[rel])
            require(all(sha256(read(root / rel)) == row[phase] for rel, row in rows.items()),
                    'Verify all installed TDD source hashes')

        if action in {'install', 'reinstall'}:
            try:
                switch_to(trials, 'after')
            except BaseException:
                switch_to(originals, 'before')
                raise
            status = 'installed_RF_OFF'
        else:
            switch_to(originals, 'before')
            status = 'restored_RF_OFF'
        return {'status': status, 'sha256': {rel: sha256(read(root / rel)) for rel in rows}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('show-plan', 'install', 'reinstall', 'restore'))
    parser.add_argument('--ue-launcher', choices=tuple(UE_LAUNCHER_SHA), default='tx-fine',
                        help='Use the same UE launcher variant for install, restore and reinstall.')
    args = parser.parse_args()
    helper = WORKSPACE / 'nr_tdd_profile.py'
    raw = helper.read_bytes()
    before = transformed(HELPER, raw, restore=True) if args.action == 'restore' and sha256(raw) != HELPER_SHA else raw
    require(sha256(before) == HELPER_SHA, 'Workspace TDD helper does not match the reviewed preimage')
    after = transformed(HELPER, before)
    stage = 'ulcap_tdd_20261123_' + args.ue_launcher.replace('-', '_')
    host_settings = {
        role: {'root': root, 'stage': stage,
               'before_sha256': {HELPER: HELPER_SHA, **({LAUNCHER: UE_LAUNCHER_SHA[args.ue_launcher]} if role == 'ue' else {})}}
        for role, root in HOST_ROOT.items()
    }
    summary = {'ue_launcher': args.ue_launcher, 'private_stage': stage, 'new_tdd_helper_sha256': sha256(after),
               'profiles': {'dl4ul5': [4, 6, 4, 4, 5], 'dl5ul4s10': [5, 10, 4, 0, 4]}, 'hosts': host_settings}
    if args.action == 'show-plan':
        print(json.dumps(summary, indent=2))
        return

    sys.path.insert(0, str(WORKSPACE))
    from remote_ops import run

    program = 'import hashlib,json,os,sys,tempfile\nfrom pathlib import Path\n'
    program += '\n'.join(inspect.getsource(f) for f in (sha256, require, transformed, atomic_write, host_action))
    program += '\nprint(json.dumps(host_action(json.loads(sys.argv[1]))))'
    compile(program, '<remote TDD transaction>', 'exec')

    def on_host(role, action, **extras):
        settings = {**host_settings[role], 'action': action, **extras}
        command = 'sudo -n python3 -c ' + shlex.quote(program) + ' ' + shlex.quote(json.dumps(settings))
        result = run(role, command, 45)
        require(result.get('exit') == 0, f"{role} {action} failed: {result.get('stderr', '')[-1200:]}")
        return json.loads(result['stdout'])

    statuses = {}
    if args.action in {'install', 'reinstall'}:
        check = 'preflight' if args.action == 'install' else 'verify-reinstall'
        preflight = {role: on_host(role, check) for role in HOST_ROOT}
        require(all(plan['after_sha256'][HELPER] == sha256(after) for plan in preflight.values()), 'Host and workspace TDD helpers differ')
        attempted = []
        try:
            for role in HOST_ROOT:
                attempted.append(role)
                statuses[role] = on_host(role, args.action, after_sha256=preflight[role]['after_sha256'])
            require(helper.read_bytes() == before, 'Workspace TDD helper changed during host install')
            atomic_write(helper, after)
        except BaseException as error:
            rollback_errors = []
            for role in reversed(attempted):
                try:
                    on_host(role, 'restore')
                except BaseException as rollback_error:
                    rollback_errors.append(str(rollback_error))
            if rollback_errors:
                raise RuntimeError('Install failed. Check transaction state on host: ' + '; '.join(rollback_errors)) from error
            raise
    else:
        for role in HOST_ROOT:
            on_host(role, 'verify-restore')
        for role in ('ue', 'gnb'):
            statuses[role] = on_host(role, 'restore')
        workspace = helper.read_bytes()
        require(workspace in (before, after), 'Workspace helper changed during host restore')
        if workspace == after:
            atomic_write(helper, before)
    print(json.dumps({'action': args.action, 'hosts': statuses, 'workspace_helper_sha256': sha256(helper.read_bytes())}))


if __name__ == '__main__':
    main()
