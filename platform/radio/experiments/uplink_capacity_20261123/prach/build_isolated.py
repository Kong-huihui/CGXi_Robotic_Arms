"""Build a one-object gNB candidate using the exact installed link inputs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import time


ROOT = Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
BUILD = ROOT / 'ran/build-dpdkrf'
ACTIVE = BUILD / 'nr-softmodem'
ACTIVE_SHA = '6190e36c59956c472e56f4e9b9c7b01c0dd3bae3e7e0327cf8a4302f5c4e56d7'
SOURCE_REL = Path('openair1/SCHED_NR/nr_prach_procedures.c')
SOURCE = ROOT / 'ran' / SOURCE_REL
SOURCE_SHA = 'd5671610611c5c647dd83e8c298b273c07a61346b16df91eadfef22f76a78c8a'
CANDIDATE_SOURCE_SHA = '50e831626f74b1745c792c13c482f61e7a03ae21a6a75ac0288d54da7bdd3428'
ORIGINAL_PHY = BUILD / 'libSCHED_NR_LIB.a'
ORIGINAL_PHY_SHA = '245507a1b4a500f756387a38b9df0904c58ea79065f8ce388e12d95b5819df5d'
ORIGINAL_OBJECT = BUILD / 'CMakeFiles/SCHED_NR_LIB.dir' / (str(SOURCE_REL) + '.o')
ORIGINAL_OBJECT_SHA = '59ca43a1f2b9688f316123478e9b7c830949bf66d34520ad2ed1626b09a97cc1'
L2 = ROOT / 'private/gnb-dci-budget-20261119/stage/libL2_NR.a'
L2_SHA = 'ef0e65b77399a2936ad8090cbcfae462b28ea3a5706a7c3de96f1e38327c6de4'
PATCH_NAME = 'prach-rx-observation.patch'


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def identity(path):
    stat = path.stat()
    return {'sha256': sha(path), 'mtime_ns': stat.st_mtime_ns,
            'bytes': stat.st_size, 'mode': stat.st_mode & 0o777}


def idle():
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            comm = (proc / 'comm').read_text().strip()
            argv = (proc / 'cmdline').read_bytes().split(b'\0')
        except (FileNotFoundError, ProcessLookupError):
            continue
        require(comm not in {'nr-softmodem', 'nr-uesoftmodem', 'iperf3'}, 'Active radio or throughput process')
        require(not any(Path(os.fsdecode(x)).name == 'radio_session.py' for x in argv if x), 'Active radio supervisor')


def change_option(args, flag, value):
    require(args.count(flag) == 1, 'Unexpected compiler/linker flag count: ' + flag)
    args[args.index(flag) + 1] = str(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--patch-sha', required=True)
    args = parser.parse_args()
    operation = Path(__file__).resolve().parent
    require(operation.parent == ROOT / 'private' and operation.name.startswith('ulcap_prach_diag_'),
            'Use a dedicated private operation directory')
    require(re.fullmatch('[a-f0-9]{64}', args.patch_sha), 'Expected SHA-256 of reviewed patch')
    patch = operation / PATCH_NAME
    expected = {ACTIVE: ACTIVE_SHA, SOURCE: SOURCE_SHA, ORIGINAL_PHY: ORIGINAL_PHY_SHA,
                ORIGINAL_OBJECT: ORIGINAL_OBJECT_SHA, L2: L2_SHA, patch: args.patch_sha}
    idle()
    for path, digest in expected.items():
        require(path.is_file() and sha(path) == digest, f'Input SHA-256 differs: {path}')
    changed_paths = [line for line in patch.read_text().splitlines() if line.startswith(('--- ', '+++ '))]
    require(len(changed_paths) == 2, 'Patch must target one production file')
    for expected_prefix, line in zip(('--- ', '+++ '), changed_paths):
        require(line.startswith(expected_prefix) and line[4:].split()[0].endswith('/' + str(SOURCE_REL)),
                'Unexpected patch target: ' + line)
    stage = operation / 'stage'
    stage.mkdir(mode=0o700)
    receipt = {'schema': 1, 'operation': str(operation), 'status': 'building',
               'active_main_sha256': ACTIVE_SHA, 'source_before_sha256': SOURCE_SHA,
               'patch_sha256': args.patch_sha, 'l2_archive_sha256': L2_SHA,
               'rf_started': False, 'production_files_replaced': False,
               'started_unix': time.time(), 'commands': []}

    def run(command, label, timeout=180):
        result = subprocess.run(list(map(str, command)), cwd=BUILD, text=True,
                                errors='replace', capture_output=True, timeout=timeout)
        receipt['commands'].append({'label': label, 'exit': result.returncode,
                                    'stdout': result.stdout[-5000:] if label != 'ninja-commands' else '',
                                    'stderr': result.stderr[-5000:]})
        require(result.returncode == 0, f'{label}: {result.stderr[-1800:]}')
        return result.stdout

    before = {}
    try:
        lines = run(['ninja', '-t', 'commands', 'nr-softmodem'], 'ninja-commands').splitlines()
        compile_commands = [shlex.split(line) for line in lines if ' -c ' + str(SOURCE) in line]
        link_commands = [shlex.split(line) for line in lines if ' -o nr-softmodem ' in line]
        require(len(compile_commands) == len(link_commands) == 1, 'Compile and link commands must be unique')
        compile_args = compile_commands[0]
        require(compile_args[:2] == ['/usr/bin/ccache', '/usr/bin/cc'], 'Unexpected C compile command')
        require(Path(compile_args[compile_args.index('-o') + 1]) == ORIGINAL_OBJECT.relative_to(BUILD),
                'Compiler output is not the bound production object')
        compile_args = compile_args[1:]
        link_args = link_commands[0]
        require(link_args[:3] == [':', '&&', '/usr/bin/c++'] and link_args[-2:] == ['&&', ':'],
                'Unexpected C++ link command')
        link_args = link_args[2:-2]
        require(not set(compile_args + link_args) & {'&&', ';', '|', '>', '<', '||'}, 'Unexpected shell operator')
        require(link_args.count('libSCHED_NR_LIB.a') >= 1 and link_args.count('libL2_NR.a') >= 1,
                'Link command does not include the expected static libraries')
        linked_files = {BUILD / v for v in link_args if not v.startswith('-') and (BUILD / v).is_file()}
        protected = set(expected) | linked_files | {BUILD / 'CMakeCache.txt', BUILD / 'build.ninja'}
        before = {str(p): identity(p) for p in sorted(protected)}
        link_args = [str(L2) if v == 'libL2_NR.a' else v for v in link_args]
        baseline = stage / 'baseline-nr-softmodem'
        change_option(link_args, '-o', baseline)
        nice = ['nice', '-n', '19', 'taskset', '-c', '0']
        run(nice + link_args, 'baseline-link')
        receipt['baseline_link_sha256'] = sha(baseline)
        require(receipt['baseline_link_sha256'] == ACTIVE_SHA, 'Byte-identical baseline relink failed')

        candidate_source = stage / SOURCE.name
        run(['patch', '--batch', '--forward', '--fuzz=0', '--no-backup-if-mismatch',
             '--output', candidate_source, SOURCE, '--input', patch], 'apply-reviewed-patch')
        receipt['source_candidate_sha256'] = sha(candidate_source)
        require(receipt['source_candidate_sha256'] == CANDIDATE_SOURCE_SHA,
                'Patched source differs from independently verified candidate')
        obj = stage / ORIGINAL_OBJECT.name
        compile_args[1:1] = ['-iquote', str(SOURCE.parent)]
        for flag, value in (('-c', candidate_source), ('-o', obj),
                            ('-MF', obj.with_suffix('.o.d')), ('-MT', obj)):
            change_option(compile_args, flag, value)
        run(nice + compile_args, 'candidate-compile')
        archive = stage / ORIGINAL_PHY.name
        shutil.copy2(ORIGINAL_PHY, archive)
        members = run(['ar', 't', archive], 'archive-member-order-before').splitlines()
        require(members.count(obj.name) == 1, 'Expected one copy of the PHY object in the archive')
        run(['ar', 'r', archive, obj], 'archive-replace-one-object')
        run(['ranlib', archive], 'archive-index')
        require(run(['ar', 't', archive], 'archive-member-order-after').splitlines() == members,
                'Archive membership or order changed')

        candidate = stage / ACTIVE.name
        link_args = [str(archive) if v == 'libSCHED_NR_LIB.a' else v for v in link_args]
        change_option(link_args, '-o', candidate)
        run(nice + link_args, 'candidate-link')
        dependencies = run(['ldd', '-r', candidate], 'candidate-dependencies')
        require('not found' not in dependencies and 'undefined symbol' not in dependencies,
                'Candidate has unresolved runtime dependencies')
        require(sha(candidate) != ACTIVE_SHA, 'Candidate executable is unchanged')
        receipt.update(status='isolated_built_not_installed', candidate_main_sha256=sha(candidate),
                       candidate_object_sha256=sha(obj), candidate_archive_sha256=sha(archive),
                       changed_archive_members=[obj.name], candidate_path=str(candidate))
    except BaseException as error:
        receipt.update(status='failed_not_installed', error=repr(error))
        raise
    finally:
        after = {name: identity(Path(name)) for name in before}
        receipt['protected_inputs'] = before
        receipt['protected_unchanged'] = after == before
        receipt['finished_unix'] = time.time()
        with (operation / 'built-manifest.json').open('x') as stream:
            json.dump(receipt, stream, indent=2)
            stream.write('\n')
        require(receipt['protected_unchanged'], 'One or more protected inputs changed during build')
    print(json.dumps({k: v for k, v in receipt.items() if k not in {'protected_inputs', 'commands'}}))


if __name__ == '__main__':
    main()
