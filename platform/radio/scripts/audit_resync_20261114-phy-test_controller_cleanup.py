"""Exercise actual controller finally AST with all remote effects mocked.

No credentials, network, process signals, RF, or production writes are used.
The platform stop branch is executed from its actual file via runpy while its
remote_ops import is replaced by a rejecting/recording fake module.
"""
from pathlib import Path
import ast
import contextlib
import hashlib
import io
import json
import runpy
import sys
import types


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
CONTROLLER = ROOT / 'run_controlled_case.py'
PLATFORM = ROOT / 'platform_control.py'
source = CONTROLLER.read_text(encoding='utf-8')
tree = ast.parse(source)
candidates = [node.finalbody for node in ast.walk(tree)
              if isinstance(node, ast.Try)
              and any(isinstance(n, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == 'recovery_cleanup_errors'
                              for t in n.targets) for n in node.finalbody)]
assert len(candidates) == 1
code = compile(ast.fix_missing_locations(ast.Module(body=candidates[0], type_ignores=[])),
               str(CONTROLLER), 'exec')


def scenario(ue_fails=False, extra_fails=False, upf_fails=False):
    calls = []
    fake_remote = types.ModuleType('remote_ops')

    def remote_run(role, command, timeout=60):
        assert role in ('ue', 'gnb')
        assert command.startswith('sudo -n python3 -c ')
        # Only platform's exact stop script may reach this fake. Never execute it.
        assert 'Owned radio remains after supervisor exit' in command
        calls.append('platform_stop_' + role)
        return {'exit': 7 if ue_fails and role == 'ue' else 0,
                'stdout': '', 'stderr': 'INJECTED_STOP_FAILURE' if ue_fails and role == 'ue' else ''}

    fake_remote.run = remote_run
    fake_recovery = types.ModuleType('recovery_probe')

    def extra_stop(run, case):
        calls.append('extra_stop_' + case)
        if extra_fails and case.endswith('-g2'):
            raise RuntimeError('INJECTED_EXTRA_STOP_FAILURE')
        return {'already_exited': True}

    fake_recovery.stop_gnb = extra_stop

    def invoke(script, args):
        assert script == 'platform_control.py' and args == ['stop', 'cleanup_test']
        previous_argv = sys.argv
        try:
            sys.argv = [str(PLATFORM), *args]
            runpy.run_path(str(PLATFORM), run_name='__main__')
        finally:
            sys.argv = previous_argv

    def persistent_run(role, command, timeout):
        assert role == 'gnb' and '--restore --state ' in command
        calls.append('upf_restore')
        return {'exit': 8 if upf_fails else 0, 'stdout': '', 'stderr': ''}

    previous_modules = {key: sys.modules.get(key) for key in ('remote_ops', 'recovery_probe')}
    sys.modules.update(remote_ops=fake_remote, recovery_probe=fake_recovery)
    env = {'extra_gnb_cases': ['cleanup_test-g1', 'cleanup_test-g2'],
           'continuity_cases': {},
           'persistent_run': persistent_run, 'invoke': invoke,
           'a': types.SimpleNamespace(name='cleanup_test'), 'outcome': {}, 'json': json,
           'upf_buffer_attempted': True, 'upf_state': '/only/a/mock/state.json',
           'upf_helper': '/only/a/mock/helper.py'}
    raised = None
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output):
            try:
                exec(code, env)
            except BaseException as error:
                raised = type(error).__name__
    finally:
        for key, value in previous_modules.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value

    assert calls == ['extra_stop_cleanup_test-g2', 'extra_stop_cleanup_test-g1',
                     'platform_stop_ue', 'platform_stop_gnb', 'upf_restore'], calls
    assert env['outcome']['cleanup'] == ('requires_inspection' if ue_fails or extra_fails
                                        else 'owned_supervisors_exited')
    assert env['outcome']['upf_buffer'] == ('restore_requires_inspection' if upf_fails
                                           else 'restored_original_getter')
    assert raised == ('AssertionError' if upf_fails else None), raised
    return {'injected': {'ue_stop_failure': ue_fails, 'extra_gnb_stop_failure': extra_fails,
                         'upf_restore_failure': upf_fails},
            'calls': calls, 'outcome': env['outcome'], 'raised': raised, 'passed': True}


report = {'scope': 'Local effect-free fault injection into actual controller finally AST and actual platform stop branch.',
          'source_sha256': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in (CONTROLLER, PLATFORM, ROOT / 'recovery_probe.py')},
          'scenarios': [scenario(), scenario(ue_fails=True),
                        scenario(ue_fails=True, extra_fails=True),
                        scenario(ue_fails=True, extra_fails=True, upf_fails=True)],
          'limitations': ['Tests prove control-flow attempts and honest error labeling under injected returns/exceptions.',
                          'They do not prove remote processes terminate, channels remain available, or OS settings restore after host failure.']}
target = Path(__file__).with_name('controller-cleanup-fault-injection.json')
target.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'passed': len(report['scenarios']), 'report': str(target)}))
