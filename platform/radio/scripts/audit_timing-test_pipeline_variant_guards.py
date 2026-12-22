"""Local safety-contract tests; no SSH, CMake invocation, build, or RF."""
from pathlib import Path, PurePosixPath
import importlib.util
import json
import tempfile
from unittest.mock import patch

script = Path(__file__).with_name('build_ue_pipeline_variant.py')
spec = importlib.util.spec_from_file_location('pipeline_variant',script)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
checks = []


def success(name, fn):
    fn(); checks.append({'name':name,'pass':True})


def rejected(name, fn):
    try:
        fn()
    except (AssertionError, RuntimeError):
        checks.append({'name':name,'pass':True}); return
    raise AssertionError('Expected guard rejection: '+name)


cache3 = 'NRUE_RX_TO_TX_SLOTS:STRING=3\nAVX512:BOOL=OFF\nCMAKE_GENERATOR:INTERNAL=Ninja\n'
cache5 = cache3.replace('SLOTS:STRING=3','SLOTS:STRING=5')
baseline = m.cache_values(cache3)
success('pipeline-only cache change accepted',lambda:m.verify_cache(cache5,5,baseline))
rejected('wrong pipeline cache rejected',lambda:m.verify_cache(cache3,5,baseline))
rejected('extra optimization change rejected',lambda:m.verify_cache(cache5.replace('OFF','ON'),5,baseline))
rejected('cache type mismatch rejected',lambda:m.verify_cache(cache5.replace('SLOTS:STRING','SLOTS:BOOL'),5,baseline))
commands = '\n'.join('/usr/bin/cc -D'+m.MACRO+'=5 -o CMakeFiles/test'+str(i)+'.o -c /owned/ran/'+source
                     for i,source in enumerate(m.SENSITIVE))
success('all sensitive object commands prove5',lambda:m.verify_commands(commands,5))
rejected('one stale object compile command rejected',lambda:m.verify_commands(commands.replace(m.MACRO+'=5',m.MACRO+'=3',1),5))
rejected('duplicate sensitive compile unit rejected',lambda:m.verify_commands(commands+'\n'+commands.splitlines()[0],5))
rejected('missing sensitive compile unit rejected',lambda:m.verify_commands('\n'.join(commands.splitlines()[:-1]),5))
rejected('unrelated target macro mismatch also rejected',lambda:m.verify_commands(commands+'\n/usr/bin/cc -D'+m.MACRO+'=3 -o other.o -c /owned/other.c',5))
with patch.object(m,'source_state',return_value={'head':'different'}):
    rejected('source drift aborts restoration',lambda:m.assert_source({'head':'baseline'}))
observed=Path(__file__).with_name('pipeline_build_execution')/'baseline-dry-run.json'
if observed.exists():
    text=json.loads(observed.read_text())['stdout']
    repo=PurePosixPath('/home/kong/fix_oran/hardware_migration_20261113/ran')
    with patch.object(m,'REPO',repo),patch.object(m,'BUILD',repo/'build-dpdkrf'):
        success('exact three observed always-run generator recipes accepted',lambda:m.verify_baseline_dry_run(text))
        for suffix,bad in [('compiler',text+'\n[4/4] /usr/bin/cc -c x.c -o x.o\n'),
                           ('chained action',text.replace('bnProc_gen_128 .','bnProc_gen_128 . && evil')),
                           ('unknown checker',text.replace('_check_vcd','other_checker'))]:
            rejected('baseline rejects '+suffix,lambda bad=bad:m.verify_baseline_dry_run(bad))

with tempfile.TemporaryDirectory(prefix='pipeline-guard-') as temp:
    base = Path(temp); build = base/'build'; build.mkdir()
    out = base/'operation'; (out/'baseline3/files').mkdir(parents=True)
    original_exe = b'original source-matched pipeline3 exe\n'
    original_lib = b'original source-matched pipeline3 library\n'
    (build/m.TARGET).write_bytes(original_exe)
    (build/'libtest.so').write_bytes(original_lib)
    (build/'CMakeCache.txt').write_text(cache3)
    with patch.object(m,'BUILD',build):
        outputs = m.build_outputs()
        for name in outputs:
            (out/'baseline3/files'/name).write_bytes((build/name).read_bytes())
        (out/'baseline3/CMakeCache.txt').write_text(cache3)
        baseline_record = {'source':{},'runtime_dependencies':{},'outputs':outputs,'cache_values':baseline,'generated_inputs':{}}
        calls = []
        class FakeRunner:
            state = {}
            def __init__(self,fail=False):
                self.out=out; self.fail=fail; self.state={}
            def update(self,phase,**kwargs):
                self.state.update(phase=phase,**kwargs)
            def configure(self,slots,label):
                calls.append(('configure',slots))
                assert slots == 3 and (build/'CMakeCache.txt').read_text() == cache3
            def build(self,label):
                calls.append(('complete_target',m.TARGET))
                if self.fail: raise RuntimeError('simulated compiler failure')
                (build/m.TARGET).write_bytes(b'rebuilt3 with changed build date\n')
                (build/'libtest.so').write_bytes(b'rebuilt3 changed ELF build-id\n')
        with patch.object(m,'assert_rf_off'),patch.object(m,'assert_source'),patch.object(m,'build_proof'),patch.object(m,'generated_input_state',return_value={}):
            (build/m.TARGET).write_bytes(b'pipeline5 exe')
            (build/'CMakeCache.txt').write_text(cache5)
            runner=FakeRunner()
            m.restore(runner,baseline_record)
            assert calls == [('configure',3),('complete_target',m.TARGET)]
            assert (build/m.TARGET).read_bytes() == original_exe
            assert (build/'libtest.so').read_bytes() == original_lib
            assert runner.state['main_build_restored'] and runner.state['baseline_outputs_exact']
            comparison=json.loads((out/'restore3-regenerated-output-comparison.json').read_text())
            assert set(comparison['changed']) == {m.TARGET,'libtest.so'}
            checks.append({'name':'complete rebuild3 precedes exact executable/library restore and differences are recorded','pass':True})
            (build/m.TARGET).write_bytes(b'pipeline5 exe again')
            failed=FakeRunner(fail=True)
            rejected('failed complete-target3 never masquerades as restored',lambda:m.restore(failed,baseline_record))
            assert (build/m.TARGET).read_bytes() == b'pipeline5 exe again'
            assert failed.state['main_build_restored'] is False
            checks.append({'name':'failure retains explicit incomplete state and does not copy old exe over dirty5 objects','pass':True})

result={'status':'PASS','checks':checks,'count':len(checks),
        'scope':'Local pure-function and mocked restoration tests; no live UE preflight/build has run.'}
Path(__file__).with_name('pipeline-variant-local-validation.json').write_text(json.dumps(result,indent=2))
print(json.dumps({'status':result['status'],'checks':len(checks)}))
