"""Build an isolated UE candidate from the installed UE's exact link inputs."""

import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import time


ROOT = Path('/home/kong/fix_oran/hardware_migration_20261113')
BUILD = ROOT / 'ran/build-dpdkrf'
PRIVATE = ROOT / 'private'
ACTIVE = BUILD / 'nr-uesoftmodem'
ACTIVE_SHA = 'ee64cf51af3c9f515ab1385e96687b0a387b50e1cd5b44a726a67a401545febe'
SOURCE_REL = Path('openair2/NR_UE_PHY_INTERFACE/NR_IF_Module.c')
SOURCE = ROOT / 'ran' / SOURCE_REL
SOURCE_SHA = 'a4f6e4f7b062b2bb224f3f99a038b938aee98a7adeeb2b90dd379c1c78071509'
POSTIMAGE_SHA = 'd83a14ba0ed277a3da5384322e01a7a17204e515c969fd0a8b6b1bf231f29531'
ORIGINAL_OBJECT = BUILD / 'CMakeFiles/NR_L2_UE.dir' / (str(SOURCE_REL) + '.o')
ORIGINAL_OBJECT_SHA = '9d0bdd6630147b37fd59b5d6019c80222b72cd4e8626c5865a8e815bdce35140'
PATCH_SHA = 'fef0bb8a35371eeaaff2f851e5d31b7cbbe556ff030e750597ce0ec554074822'
L2_TOKEN = 'libNR_L2_UE.a'
L2 = PRIVATE / 'invalid-ul-config-20261119/stage' / L2_TOKEN
FO_STAGE = PRIVATE / 'ue-fo-llr-20261116T074934/stage'
EXACT_LINK_INPUTS = {
    'CMakeFiles/nr-uesoftmodem.dir/executables/nr-ue.c.o': (
        FO_STAGE / 'nr-ue.c.o',
        '5b2bc88b7b807d01ebfadeae7777a94eea602c3661ef841d87bf1ee50f6c492d',
    ),
    'libPHY_NR_UE.a': (
        PRIVATE / 'so101-targeted-ssb-20261120/stage/libPHY_NR_UE.a',
        '3c73c77b1b34b90ed4b80674da8df5e9192e8127664bcd60f544ef18d15f050c',
    ),
    L2_TOKEN: (L2, '89848d2f532ff149732fe75c614d632c66cf1467b7b55b021b226b75deb9e1ae'),
    'openair1/PHY/nr_phy_common/libnr_phy_common.a': (
        FO_STAGE / 'libnr_phy_common.a',
        'eb4511b81c358aeb0931fa6c39b9e07d4345a1140570e40a5a6d71c2a2619164',
    ),
    'libnr_rrc.a': (
        PRIVATE / 'reestab-xer-20261116T095107/stage/libnr_rrc.a',
        '552ec0dd93250e71719855f9116d546844576f21be847ccc7caabea51c3c735e',
    ),
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def identity(path):
    info = path.stat()
    return {'sha256': sha(path), 'bytes': info.st_size,
            'mode': info.st_mode & 0o777, 'mtime_ns': info.st_mtime_ns}


def idle():
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            comm = (proc / 'comm').read_text().strip()
            argv = (proc / 'cmdline').read_bytes().split(b'\0')
        except (FileNotFoundError, ProcessLookupError):
            continue
        require(comm not in {'nr-uesoftmodem', 'nr-softmodem', 'iperf3'}, 'Active radio or throughput process')
        require(not any(Path(os.fsdecode(arg)).name.endswith('radio_session.py') for arg in argv if arg),
                'Active radio supervisor')


def option(args, flag):
    require(args.count(flag) == 1 and args.index(flag) < len(args) - 1,
            f'Expected one command option with a value: {flag}')
    return args.index(flag) + 1


def archive_hashes(archive, members):
    return {
        name: hashlib.sha256(subprocess.check_output(['ar', 'p', archive, name], cwd=BUILD, timeout=30)).hexdigest()
        for name in members
    }


def main():
    operation = Path(__file__).resolve().parent
    require(operation.parent == PRIVATE and operation.name.startswith('ulcap_ue_dci_'),
            'Place the script in a dedicated private UE DCI build directory')
    os.umask(0o077)
    archived_source = operation / SOURCE.name
    patch = operation / 'preserve-dl-dci-widths.patch'
    expected = {ACTIVE: ACTIVE_SHA, SOURCE: SOURCE_SHA, archived_source: SOURCE_SHA,
                ORIGINAL_OBJECT: ORIGINAL_OBJECT_SHA, patch: PATCH_SHA, **dict(EXACT_LINK_INPUTS.values())}
    idle()
    for path, digest in expected.items():
        require(path.is_file() and sha(path) == digest, f'Input SHA-256 differs: {path}')
    require(SOURCE.read_bytes() == archived_source.read_bytes(), 'Archived and installed sources differ')

    stage = operation / 'stage'
    stage.mkdir(mode=0o700)
    receipt = {'schema': 1, 'status': 'building', 'operation': str(operation),
               'active_main_sha256': ACTIVE_SHA, 'source_before_sha256': SOURCE_SHA,
               'patch_sha256': PATCH_SHA, 'rf_started': False,
               'production_files_replaced': False, 'started_unix': time.time(), 'commands': []}

    def run(command, label, cwd=BUILD):
        result = subprocess.run(list(map(str, command)), cwd=cwd, text=True,
                                errors='replace', capture_output=True, timeout=180)
        receipt['commands'].append({'label': label, 'exit': result.returncode,
                                    'stdout': result.stdout[-4000:] if label != 'ninja-commands' else '',
                                    'stderr': result.stderr[-5000:]})
        require(result.returncode == 0, f'{label}: {result.stderr[-1800:]}')
        return result.stdout

    before = {}
    try:
        lines = run(['ninja', '-t', 'commands', ACTIVE.name], 'ninja-commands').splitlines()
        compile_commands = [shlex.split(line) for line in lines if ' -c ' + str(SOURCE) in line]
        link_commands = [shlex.split(line) for line in lines if ' -o ' + ACTIVE.name + ' ' in line]
        require(len(compile_commands) == len(link_commands) == 1, 'Expected unique compile and link commands')
        compile_args = compile_commands[0]
        if compile_args[0] == '/usr/bin/ccache':
            compile_args = compile_args[1:]
        require(compile_args[0] == '/usr/bin/cc', 'Unexpected C compiler')
        require(BUILD / compile_args[option(compile_args, '-o')] == ORIGINAL_OBJECT,
                'Compiler output does not match the bound object')
        require(compile_args[option(compile_args, '-c')] == str(SOURCE), 'Unexpected compiler input')
        link_args = link_commands[0]
        require(link_args[:3] == [':', '&&', '/usr/bin/c++'] and link_args[-2:] == ['&&', ':'],
                'Unexpected C++ link command')
        link_args = link_args[2:-2]
        require(not set(compile_args + link_args) & {'&&', ';', '|', '>', '<', '||'}, 'Unexpected shell operator')
        require(all(token in link_args for token in EXACT_LINK_INPUTS), 'A baseline link override is missing')
        linked_files = {BUILD / token for token in link_args if not token.startswith('-') and (BUILD / token).is_file()}
        protected = set(expected) | linked_files | {BUILD / 'CMakeCache.txt', BUILD / 'build.ninja'}
        before = {str(path): identity(path) for path in sorted(protected)}

        link_args = [str(EXACT_LINK_INPUTS[token][0]) if token in EXACT_LINK_INPUTS else token for token in link_args]
        baseline = stage / 'baseline-nr-uesoftmodem'
        output_index = option(link_args, '-o')
        link_args[output_index] = str(baseline)
        low_priority = ['nice', '-n', '19', 'taskset', '-c', '0']
        idle()
        run(low_priority + link_args, 'baseline-link')
        receipt['baseline_link_sha256'] = sha(baseline)
        require(receipt['baseline_link_sha256'] == ACTIVE_SHA, 'Byte-identical baseline relink failed')

        source_tree = stage / 'source'
        candidate_source = source_tree / SOURCE_REL
        candidate_source.parent.mkdir(parents=True)
        shutil.copyfile(archived_source, candidate_source)
        apply = ['git', '-c', 'core.autocrlf=false', 'apply']
        run(apply + ['--check', patch], 'check-reviewed-patch', cwd=source_tree)
        run(apply + [patch], 'apply-reviewed-patch', cwd=source_tree)
        receipt['source_candidate_sha256'] = sha(candidate_source)
        require(receipt['source_candidate_sha256'] == POSTIMAGE_SHA, 'Patched source differs from the reviewed postimage')

        obj = stage / ORIGINAL_OBJECT.name
        compile_args[1:1] = ['-iquote', str(SOURCE.parent)]
        for flag, value in (('-c', candidate_source), ('-o', obj), ('-MF', obj.with_suffix('.o.d')), ('-MT', obj)):
            compile_args[option(compile_args, flag)] = str(value)
        idle()
        run(low_priority + compile_args, 'candidate-compile')

        archive = stage / L2_TOKEN
        shutil.copyfile(L2, archive)
        members = run(['ar', 't', L2], 'archive-members-before').splitlines()
        require(len(members) == len(set(members)) and obj.name in members, 'Archive members must be unique')
        base_members = archive_hashes(L2, members)
        require(base_members[obj.name] == ORIGINAL_OBJECT_SHA, 'Base archive object differs from installed build object')
        run(['ar', 'r', archive, obj], 'archive-replace-one-object')
        run(['ranlib', archive], 'archive-index')
        require(run(['ar', 't', archive], 'archive-members-after').splitlines() == members,
                'Archive membership or ordering changed')
        candidate_members = archive_hashes(archive, members)
        changed = [name for name in members if candidate_members[name] != base_members[name]]
        require(changed == [obj.name] and candidate_members[obj.name] == sha(obj),
                'Expected exactly the compiled object to differ in the archive')

        candidate = stage / ACTIVE.name
        link_args = [str(archive) if token == str(L2) else token for token in link_args]
        link_args[output_index] = str(candidate)
        idle()
        run(low_priority + link_args, 'candidate-link')
        dependencies = run(['ldd', '-r', candidate], 'candidate-dependencies')
        require('not found' not in dependencies and 'undefined symbol' not in dependencies,
                'Candidate has unresolved runtime dependencies')
        candidate_sha = sha(candidate)
        require(candidate_sha != ACTIVE_SHA, 'Candidate executable is unchanged')
        idle()
        receipt.update(status='isolated_built_not_installed', candidate_main_sha256=candidate_sha,
                       candidate_object_sha256=candidate_members[obj.name], candidate_archive_sha256=sha(archive),
                       changed_archive_members=changed, candidate_path=str(candidate))
    except BaseException as error:
        receipt.update(status='failed_not_installed', error=repr(error))
        raise
    finally:
        receipt['protected_inputs'] = before
        receipt['protected_unchanged'] = all(Path(name).is_file() and identity(Path(name)) == record
                                             for name, record in before.items())
        if not receipt['protected_unchanged']:
            receipt['status'] = 'failed_not_installed'
        receipt['finished_unix'] = time.time()
        with (operation / 'built-manifest.json').open('x') as stream:
            json.dump(receipt, stream, indent=2)
            stream.write('\n')
        require(receipt['protected_unchanged'], 'A protected input changed during the build')
    print(json.dumps({key: value for key, value in receipt.items() if key not in {'protected_inputs', 'commands'}}))


if __name__ == '__main__':
    main()
