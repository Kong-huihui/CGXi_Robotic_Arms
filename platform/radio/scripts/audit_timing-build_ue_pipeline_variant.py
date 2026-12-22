#!/usr/bin/env python3
"""Build a provenance-bound UE D=5 package, then fully rebuild and restore D=3.

Default is a read-only check/plan on the owned UE. --execute is deliberately
separate. Never starts RF, changes a source file, or touches another user's task.
Recovery: rerun with --restore /absolute/path/to/variants/NAME --execute.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time

ROOT = Path('/home/kong/fix_oran/hardware_migration_20261113')
REPO = ROOT/'ran'
BUILD = REPO/'build-dpdkrf'
TARGET = 'nr-uesoftmodem'
OPTION = 'NRUE_RX_TO_TX_SLOTS'
MACRO = 'NR_UE_CAPABILITY_SLOT_RX_TO_TX'
SENSITIVE = ('executables/nr-ue.c', 'openair1/PHY/NR_UE_TRANSPORT/nr_ntn_l1.c',
             'openair2/LAYER2/NR_MAC_UE/nr_ue_procedures.c',
             'openair2/LAYER2/NR_MAC_UE/nr_ue_scheduler.c')


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def write_json(path, value):
    tmp = path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')
    os.replace(tmp, path)


def capture(argv, cwd=None):
    return subprocess.check_output(argv, cwd=cwd, text=True,
                                   env=dict(os.environ, GIT_OPTIONAL_LOCKS='0'),
                                   stderr=subprocess.PIPE, timeout=90)


def cache_values(text):
    result = {}
    for line in text.splitlines():
        m = re.match(r'([^/#][^:=]*):([^=]+)=(.*)$', line)
        if m and m[2] not in ('INTERNAL', 'STATIC'):
            result[m[1]] = {'type':m[2], 'value':m[3]}
    return result


def verify_cache(text, slots, baseline=None):
    values = cache_values(text)
    assert values[OPTION] == {'type':'STRING', 'value':str(slots)}, values.get(OPTION)
    if baseline is not None:
        a, b = dict(values), dict(baseline)
        a.pop(OPTION); b.pop(OPTION)
        assert a == b, 'Unexpected non-pipeline public CMake cache change'
    return values


def verify_commands(text, slots):
    parsed = [(line,shlex.split(line)) for line in text.splitlines()]
    macro_compile_count = 0
    for line,args in parsed:
        definitions = [x for x in args if x.startswith('-D'+MACRO+'=')]
        if '-c' in args and definitions:
            assert definitions == ['-D'+MACRO+'='+str(slots)], definitions
            macro_compile_count += 1
    assert macro_compile_count >= len(SENSITIVE), 'Missing globally propagated target compile definitions'
    proof = {}
    for relative in SENSITIVE:
        lines = []
        for line,args in parsed:
            if '-c' in args and any(x.endswith('/'+relative) for x in args):
                definitions = [x for x in args if x.startswith('-D'+MACRO+'=')]
                assert definitions == ['-D'+MACRO+'='+str(slots)], (relative, definitions)
                assert '-o' in args
                lines.append({'command':line, 'object':args[args.index('-o')+1]})
        assert len(lines) == 1, ('Expected one target compile command', relative, len(lines))
        proof[relative] = lines[0]
    return proof


def verify_baseline_dry_run(text):
    # OAI's ALL custom targets always appear even after a complete successful
    # build. Permit only the three observed, exact generator/checker recipes;
    # any compiler, linker, CMake regeneration or unknown command remains fatal.
    t = BUILD/'common/utils/T'
    ldpc = BUILD/'openair1/PHY/CODING/nrLDPC_decoder/nrLDPC_tools/ldpc'
    bn,cn = ldpc/'generator_bnProc',ldpc/'generator_cnProc'
    allowed = [
        ['cd',str(t),'&&',str(t/'_check_vcd'),str(REPO/'common/utils/T/T_messages.txt'),str(REPO/'common/utils/T/../LOG/vcd_signal_dumper.h')],
        ['cd',str(bn),'&&','/usr/bin/cmake','-E','make_directory','bnProc128','&&','/usr/bin/cmake','-E','make_directory','bnProcPc128','&&',str(bn/'bnProc_gen_128'),'.'],
        ['cd',str(cn),'&&','/usr/bin/cmake','-E','make_directory','cnProc128','&&',str(cn/'cnProc_gen_128'),'.']]
    commands = [shlex.split(m[1]) for line in text.splitlines()
                if (m := re.match(r'^\[\d+/\d+\]\s+(.*)$',line))]
    assert commands or 'ninja: no work to do.' in text, 'Unrecognized Ninja dry-run output'
    assert all(command in allowed for command in commands), 'Baseline3 has pending compilation/linking or an unknown build action; complete target3 first'
    assert len(commands)==len(set(tuple(x) for x in commands)), 'Duplicate unexpected baseline actions'
    return commands


def generated_input_state():
    ldpc=BUILD/'openair1/PHY/CODING/nrLDPC_decoder/nrLDPC_tools/ldpc'
    folders=[ldpc/'generator_bnProc/bnProc128',ldpc/'generator_bnProc/bnProcPc128',
             ldpc/'generator_cnProc/cnProc128']
    result={}
    for folder in folders:
        files=sorted(folder.iterdir())
        assert len(files)==6 and all(p.is_file() and not p.is_symlink() and p.suffix=='.h' for p in files), \
            'Unexpected 128-bit LDPC generated header set: '+str(folder)
        result.update({str(p.relative_to(BUILD)):digest(p) for p in files})
    return result


def toolchain_record(values):
    result = {}
    names = ['cmake','ninja','readelf']
    names += [values[k]['value'] for k in ('CMAKE_C_COMPILER','CMAKE_CXX_COMPILER') if k in values]
    for name in names:
        resolved = Path(shutil.which(name) or name).resolve(strict=True)
        result[name] = {'resolved':str(resolved),'sha256':digest(resolved),
                        'version':capture([str(resolved),'--version']).splitlines()[:3]}
    return result


def source_state():
    # Includes tracked files and nonignored new helpers, so trace/control edits
    # cannot silently occur between the D=3 and D=5 builds.
    names = capture(['git','ls-files','-z','--cached','--others','--exclude-standard'], REPO).split('\0')
    files = {}
    for name in sorted(set(names)-{''}):
        path = REPO/name
        if path.is_symlink():
            files[name] = {'symlink':os.readlink(path)}
        elif path.is_file():
            files[name] = digest(path)
        elif path.is_dir():
            # A gitlink is not a file: record submodule status and tracked diff.
            files[name] = {'gitlink_head':capture(['git','rev-parse','HEAD'], path).strip(),
                           'status':capture(['git','status','--porcelain=v1','--untracked-files=all'],path),
                           'diff_sha256':hashlib.sha256(capture(['git','diff','HEAD','--binary'],path).encode()).hexdigest()}
        else:
            files[name] = {'missing':True}
    return {'head':capture(['git','rev-parse','HEAD'], REPO).strip(), 'files':files}


def assert_source(expected):
    actual = source_state()
    assert actual == expected, 'SOURCE_CHANGED: refuse rebuilding or restoring against different input source'


def assert_rf_off():
    for task in Path('/proc').glob('[0-9]*'):
        try:
            target = (task/'exe').resolve(strict=True)
            comm = (task/'comm').read_text().strip()
            if target.name in ('nr-uesoftmodem','nr-softmodem') or comm in ('nr-uesoftmodem','nr-softmodem'):
                raise RuntimeError('RF process active: PID '+task.name)
        except (FileNotFoundError, ProcessLookupError):
            pass
        except PermissionError:
            raise RuntimeError('Cannot inspect all RF process identities; run under the owned maintenance account/root')


def assert_no_other_build():
    names = {'ninja','make','cmake','cc1','cc1plus','ld','lto1'}
    for task in Path('/proc').glob('[0-9]*'):
        try:
            if (task/'comm').read_text().strip() in names:
                cwd = (task/'cwd').resolve(strict=True)
                if cwd == REPO or REPO in cwd.parents:
                    raise RuntimeError('Another build is active inside owned source tree: '+task.name)
        except (FileNotFoundError, ProcessLookupError):
            pass


def file_record(path):
    if path.is_symlink():
        return {'kind':'symlink','target':os.readlink(path), 'resolved':str(path.resolve()),
                'resolved_sha256':digest(path.resolve())}
    st = path.stat()
    return {'kind':'file','sha256':digest(path),'bytes':st.st_size,'mode':st.st_mode & 0o7777}


def build_outputs():
    paths = {BUILD/TARGET}
    paths.update(p for p in BUILD.glob('*.so*') if p.is_file() or p.is_symlink())
    return {p.name:file_record(p) for p in sorted(paths)}


def save_outputs(folder, inventory):
    folder.mkdir()
    for name, item in inventory.items():
        if item['kind'] == 'file':
            shutil.copy2(BUILD/name, folder/name)
            assert digest(folder/name) == item['sha256']
    for name, item in inventory.items():
        if item['kind'] == 'symlink':
            # Packaging aliases may only point to a file included in this bundle.
            resolved = Path(item['resolved'])
            assert resolved.parent == BUILD and resolved.name in inventory, ('External build alias', name)
            (folder/name).symlink_to(resolved.name)


def runtime_dependencies(manifest_path):
    manifest = json.loads(manifest_path.read_text())
    assert manifest.get('role') == 'ue', 'Require an owned UE runtime manifest'
    command = manifest.get('command',[])
    assert str(BUILD/TARGET) in command, 'Reference/variant manifest is not a main-build baseline'
    deps = manifest.get('mapped_libraries')
    assert isinstance(deps,dict) and deps, 'Runtime manifest lacks actually mapped library hashes'
    result = {}
    for filename, expected in deps.items():
        path = Path(filename)
        assert path.is_absolute() and path.is_file(), filename
        got = digest(path)
        assert got == expected, ('Runtime library changed since supplied manifest', filename)
        result[filename] = {'sha256':got, 'in_build':path.resolve().parent == BUILD}
    expected_exe = manifest.get('files',{}).get(str(BUILD/TARGET))
    assert expected_exe and digest(BUILD/TARGET) == expected_exe, 'Baseline executable differs from supplied runtime manifest'
    assert any('liboai_dpdkrfdevif' in x for x in result), 'No actual DPDKRF adapter mapping'
    assert any(Path(x).name == 'libdpdkrf.so' for x in result), 'No actual transport library mapping'
    return result


def verify_external_deps(deps):
    for filename, item in deps.items():
        if not item['in_build']:
            assert digest(Path(filename)) == item['sha256'], ('External runtime dependency changed', filename)


def elf_record(path):
    return {'sha256':digest(path), 'dynamic':capture(['readelf','-d',str(path)]),
            'notes':capture(['readelf','-n',str(path)])}


class Runner:
    def __init__(self, out, args, state):
        self.out, self.args, self.state = out, args, state

    def update(self, phase, **kwargs):
        self.state.update(phase=phase, updated_unix=time.time(), **kwargs)
        write_json(self.out/'state.json', self.state)

    def run(self, label, command, timeout):
        assert_rf_off()
        self.update(label+'_running', last_command=command)
        argv = ['taskset','-c',self.args.cpus,'nice','-n','10']+command
        log = self.out/(label+'.log')
        started = time.monotonic()
        with log.open('wb') as stream:
            child = subprocess.Popen(argv, cwd=BUILD, stdout=stream, stderr=subprocess.STDOUT,
                                     start_new_session=True,
                                     env=dict(os.environ,GIT_OPTIONAL_LOCKS='0'))
            try:
                while child.poll() is None:
                    if time.monotonic()-started > timeout:
                        raise TimeoutError(label+' exceeded bounded timeout')
                    assert_rf_off()
                    time.sleep(1)
            except BaseException:
                os.killpg(child.pid, signal.SIGTERM)
                try:
                    child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait()
                raise
        record = {'command':argv,'exit':child.returncode,'elapsed_seconds':time.monotonic()-started}
        self.state.setdefault('commands',{})[label] = record
        self.update(label+'_finished')
        if child.returncode:
            raise RuntimeError(label+' failed; inspect '+str(log))

    def configure(self, slots, label):
        if slots == 5:
            self.update('entering_pipeline5',main_build_restored=False)
        self.run(label, ['cmake','-S',str(REPO),'-B',str(BUILD),
                         '-D'+OPTION+':STRING='+str(slots)], 180)

    def build(self, label):
        self.run(label, ['cmake','--build',str(BUILD),'--target',TARGET,
                         '--parallel',str(self.args.jobs)], self.args.build_timeout)


def build_proof(folder, slots, baseline_cache):
    folder.mkdir(exist_ok=True)
    cache = (BUILD/'CMakeCache.txt').read_text()
    verify_cache(cache,slots,baseline_cache)
    (folder/'CMakeCache.txt').write_text(cache)
    commands = capture(['ninja','-C',str(BUILD),'-t','commands',TARGET])
    (folder/'target-commands.txt').write_text(commands)
    proof = verify_commands(commands,slots)
    for item in proof.values():
        obj = Path(item['object'])
        if not obj.is_absolute():
            obj = BUILD/obj
        assert obj.is_file(), obj
        item.update(object_sha256=digest(obj),object_mtime_ns=obj.stat().st_mtime_ns)
    write_json(folder/'compile-proof.json',proof)
    shutil.copy2(BUILD/'build.ninja',folder/'build.ninja')
    if (BUILD/'.ninja_log').exists():
        shutil.copy2(BUILD/'.ninja_log',folder/'ninja-log.txt')
    write_json(folder/'executable-elf.json',elf_record(BUILD/TARGET))
    write_json(folder/'generated-inputs.json',generated_input_state())
    return proof


def restore(runner, baseline):
    # Source drift prevents both accidental overwrite and dishonest provenance.
    assert_rf_off()
    assert_source(baseline['source'])
    verify_external_deps(baseline['runtime_dependencies'])
    runner.update('restore3_prepared', main_build_restored=False)
    shutil.copyfile(runner.out/'baseline3/CMakeCache.txt',BUILD/'CMakeCache.txt')
    runner.configure(3,'restore3_configure')
    verify_cache((BUILD/'CMakeCache.txt').read_text(),3,baseline['cache_values'])
    runner.build('restore3_complete_target')
    assert_source(baseline['source'])
    verify_external_deps(baseline['runtime_dependencies'])
    build_proof(runner.out/'restore3-proof',3,baseline['cache_values'])
    assert generated_input_state()==baseline['generated_inputs'], 'LDPC generated input content changed after full target3 restoration'
    regenerated = build_outputs()
    changed = {name:{'original':item,'regenerated':regenerated.get(name)}
               for name,item in baseline['outputs'].items() if regenerated.get(name) != item}
    write_json(runner.out/'restore3-regenerated-output-comparison.json',{
        'changed':changed,'added':{k:v for k,v in regenerated.items() if k not in baseline['outputs']},
        'meaning':'Every difference is retained, including possible build date/build-id changes; no difference is assumed harmless.'})
    assert set(regenerated) == set(baseline['outputs']), 'Unexpected runtime output set: complete target3 built, but exact baseline restoration requires review'
    # Only after complete D=3 build and matching inputs restore byte-exact original
    # executable/runtime libraries. The regenerated D=3 proof remains recorded.
    assert_rf_off()
    for name,item in baseline['outputs'].items():
        dst = BUILD/name
        if item['kind'] == 'file':
            assert not dst.is_symlink(), 'Unexpected replacement symlink'
            src = runner.out/'baseline3/files'/name
            assert digest(src) == item['sha256'], 'Backup checksum mismatch'
            shutil.copyfile(src,dst)
            os.chmod(dst,item['mode'])
        else:
            assert dst.is_symlink(), 'Expected baseline alias'
            if os.readlink(dst) != item['target']:
                dst.unlink()
                dst.symlink_to(item['target'])
    assert build_outputs() == baseline['outputs'], 'Byte-exact baseline restoration failed'
    verify_cache((BUILD/'CMakeCache.txt').read_text(),3,baseline['cache_values'])
    runner.update('main_build_restored3', main_build_restored=True,
                  baseline_outputs_exact=True, regenerated_differences=len(changed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--name', help='Fresh variants/NAME directory; no existing directory is overwritten')
    parser.add_argument('--runtime-manifest',type=Path,help='Latest owned UE baseline manifest with currently matching dependencies')
    parser.add_argument('--restore',type=Path,help='Recover a previously created variant operation; still requires --execute')
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--jobs',type=int,default=2,choices=[1,2])
    parser.add_argument('--cpus',default='0,6',choices=['0,6','6','0'])
    parser.add_argument('--build-timeout',type=int,default=1800)
    args = parser.parse_args()
    assert sys.platform.startswith('linux') and ROOT.is_dir() and BUILD.is_dir(), 'Owned UE only'
    assert ROOT.resolve() == ROOT and BUILD.resolve() == BUILD, 'Unexpected symlinked workspace'
    assert 120 <= args.build_timeout <= 7200
    assert not (args.restore and (args.name or args.runtime_manifest))
    if args.restore:
        out = args.restore.resolve()
        assert out.parent == ROOT/'variants' and (out/'baseline.json').is_file()
        baseline = json.loads((out/'baseline.json').read_text())
        assert baseline['build'] == str(BUILD)
        plan = {'action':'restore_only','output':str(out),'complete_target':TARGET,
                'restore_configure_slots':3,'restore_exact_baseline_outputs_after_full_build':True}
    else:
        assert args.name and re.fullmatch('[A-Za-z0-9_-]+',args.name), 'Provide --name'
        assert args.runtime_manifest and args.runtime_manifest.is_file(), 'Provide --runtime-manifest'
        assert args.runtime_manifest.resolve().is_relative_to(ROOT/'private'), 'Manifest must belong to an owned case'
        out = ROOT/'variants'/args.name
        assert not out.exists(), 'Use a fresh variant name'
        cache = (BUILD/'CMakeCache.txt').read_text()
        values = verify_cache(cache,3)
        assert 'CMAKE_GENERATOR:INTERNAL=Ninja' in cache, 'This helper audits Ninja command provenance'
        dependencies = runtime_dependencies(args.runtime_manifest)
        commands = capture(['ninja','-C',str(BUILD),'-t','commands',TARGET])
        verify_commands(commands,3)
        baseline_dry_run = capture(['ninja','-C',str(BUILD),'-n','-v',TARGET])
        allowed_baseline_actions = verify_baseline_dry_run(baseline_dry_run)
        plan = {'action':'build5_then_fully_restore3','output':str(out),'complete_target':TARGET,
                'jobs':args.jobs,'cpus':args.cpus,'variant_executable':str(out/'pipeline5'/TARGET),
                'runtime_manifest':str(args.runtime_manifest.resolve()),
                'warning':'Independent variant must use its own saved cache5/manifest and loader prefix; main cache is restored3.',
                'external_libraries':len(dependencies),
                'baseline_target3_dry_run':baseline_dry_run,
                'baseline_only_allowed_always_run_actions':allowed_baseline_actions,
                'generated_input_hashes':generated_input_state(),
                'steps':['snapshot3/source/dependencies','configure5','complete nr-uesoftmodem dependency build5',
                         'save exe/libraries/cache5/commands5/hash proof','restore saved cache3 + configure3',
                         'complete target3 dependency build','record regenerated3 hash differences',
                         'restore byte-exact original3 executable/libraries','verify no source/dependency drift']}
    if not args.execute:
        print(json.dumps(dict(plan,execute=False),indent=2));return
    import fcntl
    assert os.geteuid() == 0, 'Execute under root so RF identity checks cover every user without changing any other process'
    assert_rf_off()
    assert_no_other_build()
    lock = (ROOT/'private/.pipeline-variant-build.lock').open('a+')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if not args.restore:
        out.mkdir(parents=True,exist_ok=False)
        write_json(out/'state.json',{'phase':'snapshotting3_main_build_unchanged',
                   'created_unix':time.time(),'main_build_restored':True,'variant_ready':False})
        (out/'baseline3').mkdir()
        shutil.copy2(BUILD/'CMakeCache.txt',out/'baseline3/CMakeCache.txt')
        baseline = {'build':str(BUILD),'created_unix':time.time(),'cache_values':values,
                    'source':source_state(),'outputs':build_outputs(),
                    'runtime_dependencies':dependencies,'input_runtime_manifest_sha256':digest(args.runtime_manifest),
                    'generated_inputs':generated_input_state(),
                    'toolchain':toolchain_record(values)}
        save_outputs(out/'baseline3/files',baseline['outputs'])
        write_json(out/'baseline.json',baseline)
        build_proof(out/'baseline3-proof',3,values)
        write_json(out/'plan.json',plan)
    state = {'created_unix':time.time(),'main_build_restored':False,'variant_ready':False}
    if (out/'state.json').exists():
        state = json.loads((out/'state.json').read_text())
    runner = Runner(out,args,state)
    error = None
    def interrupted(sig,frame):
        raise KeyboardInterrupt('Signal '+str(sig)+'; attempting guarded D=3 restoration')
    signal.signal(signal.SIGINT,interrupted)
    signal.signal(signal.SIGTERM,interrupted)
    try:
        if not args.restore:
            assert_source(baseline['source'])
            verify_external_deps(baseline['runtime_dependencies'])
            runner.configure(5,'configure5')
            verify_cache((BUILD/'CMakeCache.txt').read_text(),5,baseline['cache_values'])
            runner.build('build5_complete_target')
            assert_source(baseline['source'])
            verify_external_deps(baseline['runtime_dependencies'])
            build_proof(out/'pipeline5-proof',5,baseline['cache_values'])
            assert generated_input_state()==baseline['generated_inputs'], 'Pipeline5 unexpectedly changed LDPC generated input content'
            outputs5 = build_outputs()
            assert set(outputs5) == set(baseline['outputs']), 'Unexpected runtime output set after build5'
            save_outputs(out/'pipeline5',outputs5)
            variant = {'actual_binary_pipeline_slots':5,'main_build_cache_after_restore':3,
                       'executable':str(out/'pipeline5'/TARGET),'executable_sha256':outputs5[TARGET]['sha256'],
                       'runtime_ld_library_path_prefix':str(out/'pipeline5'),
                       'runtime_outputs':{name:file_record(out/'pipeline5'/name) for name in outputs5},
                       'original_build_outputs5':outputs5,'external_runtime_dependencies':{
                           k:v for k,v in dependencies.items() if not v['in_build']},
                       'source_snapshot':'../baseline.json','build_proof':'../pipeline5-proof',
                       'saved_cache_sha256':digest(out/'pipeline5-proof/CMakeCache.txt'),
                       'toolchain':baseline['toolchain'],
                       'packaged_elf_records':{name:elf_record(out/'pipeline5'/name)
                           for name,item in outputs5.items() if item['kind']=='file'},
                       'rf_started':False,'launch_ready':False}
            write_json(out/'pipeline5/variant-manifest.json',variant)
            runner.update('variant5_saved', variant_ready=True)
    except BaseException as exc:
        error = type(exc).__name__+': '+str(exc)
        runner.update('build_failed_restoration_pending',error=error)
    finally:
        # A second interrupt cannot silently abort the short guard/cleanup. The
        # full rebuild remains bounded; SIGKILL still leaves state.json explicit.
        signal.signal(signal.SIGINT,signal.SIG_IGN)
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        try:
            restore(runner,baseline)
        except BaseException as exc:
            runner.update('RESTORE_FAILED_DO_NOT_LAUNCH_RF',restoration_error=type(exc).__name__+': '+str(exc))
            print(json.dumps(runner.state,indent=2))
            raise SystemExit(2)
    if error:
        runner.update('build_failed_main3_restored',error=error)
        print(json.dumps(runner.state,indent=2));raise SystemExit(1)
    if state.get('variant_ready'):
        manifest_path = out/'pipeline5/variant-manifest.json'
        manifest = json.loads(manifest_path.read_text())
        assert digest(out/'pipeline5'/TARGET) == manifest['executable_sha256']
        manifest['launch_ready'] = True
        manifest['requires_explicit_variant_aware_launcher'] = True
        write_json(manifest_path,manifest)
    runner.update('complete', rf_started=False)
    print(json.dumps(runner.state,indent=2))


if __name__ == '__main__':
    main()
