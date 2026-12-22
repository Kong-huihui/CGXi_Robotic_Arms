"""Local-only parser/gate/AST checks. Never imports remote_ops or starts SSH."""
import ast
import contextlib
import copy
import io
import json
from pathlib import Path
import unittest
from unittest import mock
import postflight as p


class Tests(unittest.TestCase):
    def valid(self):return dict(case='long170',cleanup='owned_supervisors_exited',measurement='completed',upf_buffer='restored_original_getter',started_unix=10,ended_unix=11)

    def test_outcome_gate(self):
        p.validate_outcome(self.valid(),'long170')
        for field,bad in [('case','other'),('cleanup','pending'),('measurement','running'),('upf_buffer','applied'),('ended_unix',None),('ended_unix',9)]:
            d=self.valid();d[field]=bad
            with self.subTest(field=field,bad=bad),self.assertRaises(ValueError):p.validate_outcome(d,'long170')
        for field in self.valid():
            d=self.valid();del d[field]
            with self.subTest(missing=field),self.assertRaises(ValueError):p.validate_outcome(d,'long170')

    def test_current_plan_cannot_connect(self):
        with mock.patch.object(p,'inspect_host',side_effect=AssertionError('NO CONNECTIONS')) as call:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(p.main([]),0)
            call.assert_not_called()
            blocked=p.build_plan('long170');blocked['execute_ready']=False
            with mock.patch.object(p,'build_plan',return_value=blocked),self.assertRaisesRegex(ValueError,'no_connection'):
                p.main(['--execute'])
            call.assert_not_called()

    def test_case_rejection(self):
        for case in ['', '../long170', 'a;b', 'a b', 'a\nb', '/tmp/a', 'a'*65]:
            with self.subTest(case=case),self.assertRaises(ValueError):p.build_plan(case)

    def test_known_hashes(self):
        self.assertEqual(next(iter(p.expectation('gnb')['files'].values())),p.GNB_MAIN)
        self.assertEqual(next(iter(p.expectation('ue')['files'].values())),p.UE_MAIN)

    def test_remote_ast_read_only(self):
        compile('PAYLOAD={}\n'+p.REMOTE,'<postflight-remote>','exec')
        tree=ast.parse(p.REMOTE)
        banned={'kill','killpg','system','setsockopt','write_text','write_bytes','send','sendall','recv','recvfrom','signal','restore','apply','unlink','remove','chmod','chown','rename','replace','mkdir','makedirs','exec','eval'}
        for n in ast.walk(tree):
            if isinstance(n,ast.Call):
                name=n.func.attr if isinstance(n.func,ast.Attribute) else n.func.id if isinstance(n.func,ast.Name) else ''
                self.assertNotIn(name,banned)
        # The only remote child process is the existing bounded UPF read-only entry.
        processes=[n for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and isinstance(n.func.value,ast.Name) and n.func.value.id=='subprocess']
        self.assertEqual(len(processes),1)
        self.assertEqual(processes[0].func.attr,'run')
        command=next(n for n in ast.walk(tree) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='command' for t in n.targets))
        self.assertIsInstance(command.value,ast.List)
        self.assertEqual(len(command.value.elts),3)
        self.assertEqual([ast.literal_eval(v) for v in command.value.elts[:2]],['python3','-B'])
        self.assertEqual(ast.unparse(command.value.elts[2]),'str(helper)')
        self.assertIn("sha(helper)==payload['upf_helper_sha256']",p.REMOTE)
        self.assertIn("if not args.apply:return report",(p.ROOT/'upf_socket_rcvbuf.py').read_text(encoding='utf-8'))


if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    report={'status':'passed' if result.wasSuccessful() else 'failed','tests':result.testsRun,
            'network_connections':0,'remote_code_compile':True,'negative_outcome_cases':12,'invalid_case_cases':7,
            'files':{n:p.digest(Path(__file__).with_name(n)) for n in ['postflight.py','test_postflight.py']}}
    Path(__file__).with_name('local-review.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
    raise SystemExit(0 if result.wasSuccessful() else 1)
