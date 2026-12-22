"""Bounded local parser/forwarding/report tests. No SSH or RF."""
from pathlib import Path
import contextlib
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

A = Path(__file__).resolve().parent
ROOT = A.parents[2]
sys.path.insert(0, str(ROOT))

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = ROOT
    return module

old = load('pdcp_profile_old', A / 'run_communication_profile.before.py')
new = load('pdcp_profile_new', A / 'run_communication_profile.py')

class Preview(unittest.TestCase):
    def argv(self, module, args):
        calls = []
        with patch.object(module.subprocess, 'run', side_effect=lambda cmd, **kw: (calls.append(cmd) or SimpleNamespace(returncode=0))):
            self.assertEqual(module.main(['pdcp_fixture', *args, '--dry-run']), 0)
        self.assertEqual(len(calls), 1)
        return calls[0]

    def test_default_and_explicit100_exact_original_argv(self):
        for options in ([], ['--seconds','1800','--recovery-cycles','3','--pre-recovery-tcp-seconds','20',
                '--followup-congestion','cubic','--congestion','cubic','--mcs-ceiling','18',
                '--ue-sync-iq-gain2','--prach-linear-amp','128','--fo-phase-continuous',
                '--ul-lower-band-only','--gnb-ul-outcome-diag','--gnb-chest-freq','0','--gnb-ldpc-iterations','8']):
            baseline = self.argv(old, options)
            self.assertEqual(self.argv(new, options), baseline)
            self.assertEqual(self.argv(new, options + ['--pdcp-reordering-ms','100']), baseline)

    def test200_changes_only_one_argument_value(self):
        options = ['--seconds','1800','--recovery-cycles','3','--congestion','cubic','--mcs-ceiling','18',
                   '--ue-sync-iq-gain2','--prach-linear-amp','128','--fo-phase-continuous',
                   '--ul-lower-band-only','--gnb-ul-outcome-diag']
        baseline = self.argv(old, options)
        trial = self.argv(new, options + ['--pdcp-reordering-ms','200'])
        index = baseline.index('--pdcp-reordering-ms') + 1
        self.assertEqual(trial.count('--pdcp-reordering-ms'), 1)
        self.assertEqual([(i,a,b) for i,(a,b) in enumerate(zip(baseline,trial)) if a != b], [(index,'100','200')])
        self.assertEqual(len(trial), len(baseline))

    def test_actual_underlying_dry_run_receives200_and_recovery(self):
        cmd = self.argv(new, ['--pdcp-reordering-ms','200','--seconds','1800','--recovery-cycles','3',
                  '--ue-sync-iq-gain2','--prach-linear-amp','128','--fo-phase-continuous',
                  '--ul-lower-band-only','--gnb-ul-outcome-diag'])
        done = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, check=True)
        data = json.loads(done.stdout)
        self.assertEqual(data['entrypoint'], 'run_controlled_case.py')
        args = data['arguments']
        self.assertEqual(args.count('--pdcp-reordering-ms'), 1)
        self.assertEqual(args[args.index('--pdcp-reordering-ms')+1], '200')
        self.assertGreater(args.index('--pdcp-reordering-ms'), args.index('--radio-options'))
        self.assertEqual(args[args.index('--recovery-cycles')+1], '3')
        self.assertIn('--gnb-ul-outcome-diag', args)
        self.assertIn('--verify-gnb-rx-burst', args)

    def test_invalid_timer_never_spawns(self):
        for timer in ('0','99','150','201','200.0','x'):
            with patch.object(new.subprocess,'run') as run, contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                new.main(['pdcp_fixture','--pdcp-reordering-ms',timer,'--dry-run'])
            run.assert_not_called()

    def test_acceptance_records_selection_without_changing_decision(self):
        args = SimpleNamespace(case='fixture',seconds=60,direction='dl',congestion='cubic',recovery_cycles=0)
        result = {'name':'fixture-tcp','full_window':True,'error':None,'protocol':'TCP','direction':'dl',
                  'requested_seconds':60,'congestion':'cubic','streams':1,'receiver_mbps':110.5}
        outcome = {'case':'fixture','cleanup':'owned_supervisors_exited','upf_buffer':'restored_original_getter','measurement':'completed'}
        old_report = old.evaluate_acceptance(result,outcome,args,ROOT/'evidence')
        for timer in (None,100,200):
            if timer is not None: args.pdcp_reordering_ms=timer
            report = new.evaluate_acceptance(result,outcome,args,ROOT/'evidence')
            self.assertEqual(report.pop('pdcp_reordering_ms'), timer or 100)
            self.assertEqual(report, old_report)

    def test_root_launcher_is_untouched(self):
        delivery=json.loads((A/'delivery.json').read_text())
        self.assertEqual(hashlib.sha256((ROOT/'run_communication_profile.py').read_bytes()).hexdigest(),delivery['source_raw_sha256'])

if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Preview)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    summary={'tests_run':result.testsRun,'passed':result.wasSuccessful(),'failures':len(result.failures),'errors':len(result.errors),
             'scope':'Mocked profile process dispatch plus actual run_link_trial --dry-run only; no owned-host access or RF.'}
    (A/'test-results.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8',newline='\n')
    delivery=json.loads((A/'delivery.json').read_text());delivery['tests']=summary
    (A/'delivery.json').write_text(json.dumps(delivery,indent=2)+'\n',encoding='utf-8',newline='\n')
    raise SystemExit(0 if result.wasSuccessful() else 1)
