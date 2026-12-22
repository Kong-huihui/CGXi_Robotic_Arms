"""Exercise the deployment helper against isolated synthetic files, never ROOT.
The C state-machine tests remain separate; this checks mutation/rollback guards.
"""
import importlib.util
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile

HERE=Path(__file__).parent
spec=importlib.util.spec_from_file_location('guard',HERE/'guarded_gnb_rlc_poll.py')
g=importlib.util.module_from_spec(spec); spec.loader.exec_module(g)

def expect_error(fn, label):
    try: fn()
    except (RuntimeError, ValueError, FileExistsError): return label
    raise AssertionError('Failed to reject '+label)

def invoke(args):
    saved=sys.argv
    try: sys.argv=['guard']+args; g.main()
    finally: sys.argv=saved

checks=[]
with tempfile.TemporaryDirectory(prefix='rlc-guard-fixture-') as td:
    g.ROOT=Path(td)
    g.BUILD=g.ROOT/'ran/build-dpdkrf'; g.BUILD.mkdir(parents=True)
    g.SOURCE=g.ROOT/'ran/am.c'
    g.OBJECT=g.BUILD/'am.o'; g.ARCHIVE=g.BUILD/'librlc.a'; g.MAIN=g.BUILD/'nr-softmodem'; g.DEP=g.BUILD/'am.o.d'
    changed=[g.SOURCE,g.OBJECT,g.ARCHIVE,g.MAIN]
    for i,p in enumerate(changed):
        p.write_text('baseline'+str(i)); p.chmod(0o640 if i < 3 else 0o751)
    initial_meta={str(p):g.metadata(p) for p in changed}
    g.BEFORE={str(p):g.sha(p) for p in changed}
    candidate=g.ROOT/'candidate.c'; candidate.write_text('candidate')
    g.AFTER_SOURCE=g.sha(candidate)
    protected=g.BUILD/'protected.so'; protected.write_text('protected')
    g.protected_paths=lambda:[protected]
    g.radios=lambda:[]
    g.builders=lambda:[]
    g.dry_before=lambda:'ninja: no work to do.\n'
    commands=[]
    for p in [g.OBJECT,g.ARCHIVE,g.MAIN]:
        script='from pathlib import Path; p=Path('+repr(str(p))+'); p.unlink(); p.write_text('+repr('built '+p.name)+'); p.chmod(0o600)'
        command=shlex.quote(sys.executable)+' -c '+shlex.quote(script)
        commands.append({'target':str(p),'command':command,'command_sha256':'synthetic-test-only'})
    g.commands=lambda:commands
    stage=g.ROOT/'candidates/rlc-poll-highest-v2-test'
    cpu=str(min(os.sched_getaffinity(0)))
    args=['apply','--candidate',str(candidate),'--stage',str(stage),'--cpu',cpu,'--execute']
    g.radios=lambda:[{'pid':42,'comm':'nr-softmodem','exe':'synthetic'}]
    checks.append(expect_error(lambda:invoke(args),'active-radio-blocks-before-write'))
    assert not stage.exists() and {str(p):g.sha(p) for p in changed}==g.BEFORE
    g.radios=lambda:[]
    g.builders=lambda:[{'pid':43,'exe':'gcc','cwd':str(g.BUILD)}]
    checks.append(expect_error(lambda:invoke(args),'concurrent-build-blocks-before-write'))
    assert not stage.exists()
    g.builders=lambda:[]
    g.MAIN.write_text('unexpected main')
    checks.append(expect_error(lambda:invoke(args),'changed-original-main-rejected'))
    g.MAIN.write_text('baseline3')
    candidate.write_text('wrong candidate')
    checks.append(expect_error(lambda:invoke(args),'changed-candidate-rejected'))
    candidate.write_text('candidate')
    invoke(args)
    state=json.loads((stage/'state.json').read_text())
    assert state['phase']=='complete' and g.sha(g.SOURCE)==g.AFTER_SOURCE
    assert protected.read_text()=='protected' and g.MAIN.read_text()=='built nr-softmodem'
    assert {str(p):g.metadata(p) for p in changed}==initial_meta
    checks.append('original-owner-group-mode-after-linker-recreates-files')
    checks.append('three-target-apply-and-protected-preservation')
    checks.append(expect_error(lambda:invoke(args),'double-apply-rejected'))
    rollback=['rollback','--stage',str(stage),'--execute']
    g.MAIN.write_text('newer main')
    checks.append(expect_error(lambda:invoke(rollback),'stale-rollback-rejected'))
    g.MAIN.write_text('built nr-softmodem')
    protected.write_text('new protected')
    checks.append(expect_error(lambda:invoke(rollback),'protected-mismatch-blocks-rollback'))
    protected.write_text('protected')
    invoke(rollback)
    assert {str(p):g.sha(p) for p in changed}==g.BEFORE
    assert {str(p):g.metadata(p) for p in changed}==initial_meta
    assert not g.DEP.exists()
    checks.append('exact-original-byte-hash-restore')
    failed_stage=g.ROOT/'candidates/rlc-poll-highest-v2-failed'
    failing=[dict(commands[0],command=commands[0]['command']+'; exit 7')]+commands[1:]
    g.commands=lambda:failing
    failed_args=['apply','--candidate',str(candidate),'--stage',str(failed_stage),'--cpu',cpu,'--execute']
    checks.append(expect_error(lambda:invoke(failed_args),'failed-build-prohibits-rf'))
    failed=json.loads((failed_stage/'state.json').read_text())
    assert failed['phase']=='failed_manual_rollback_required' and failed['rf_restart_forbidden']
    assert {str(p):g.metadata(p) for p in changed}==initial_meta
    invoke(['rollback','--stage',str(failed_stage),'--execute'])
    assert {str(p):g.sha(p) for p in changed}==g.BEFORE
    checks.append('failed-build-exact-rollback')
    for invalid in [g.ROOT/'outside',g.ROOT/'candidates/../../escape',g.ROOT/'candidates/wrong-prefix']:
        checks.append(expect_error(lambda:g.validate_stage(invalid),'unsafe-stage-rejected'))
print(json.dumps({'guard_tests':checks,'count':len(checks),'passed':True,'real_production_paths_touched':False}))
