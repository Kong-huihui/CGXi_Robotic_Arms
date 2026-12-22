"""Local argument/acceptance/finally fixtures; never SSH or RF."""
from pathlib import Path
import copy,importlib.util,json,sys,unittest
from types import SimpleNamespace
from unittest.mock import patch
A=Path(__file__).resolve().parent;ROOT=A.parents[2];sys.path.insert(0,str(ROOT))
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);m.ROOT=ROOT;return m
old=load('profile_old',ROOT/'run_communication_profile.py');new=load('profile_new',A/'run_communication_profile.py')
class Preview(unittest.TestCase):
    def argv(self,module,args):
        calls=[]
        with patch.object(module.subprocess,'run',side_effect=lambda a,**kw:(calls.append(a) or SimpleNamespace(returncode=0))):
            self.assertEqual(module.main(args+['--dry-run']),0)
        self.assertEqual(len(calls),1);return calls[0]
    def test_default_argv_exact(self):
        self.assertEqual(self.argv(old,['fixture']),self.argv(new,['fixture']))
    def test_long_new_options(self):
        args=['fixture','--seconds','1800','--recovery-cycles','3','--congestion','cubic','--mcs-ceiling','17','--ue-sync-iq-gain2','--prach-linear-amp','128','--fo-phase-continuous','--ul-lower-band-only','--gnb-ul-outcome-diag','--gnb-chest-freq','1','--gnb-ldpc-iterations','16']
        cmd=self.argv(new,args)
        for name,value in [('--seconds','1800'),('--recovery-cycles','3'),('--rlc-poll-stage','rlc-poll-highest-v2-ul-outcome01'),('--gnb-chest-freq','1'),('--gnb-ldpc-iterations','16')]:
            self.assertEqual(cmd.count(name),1);self.assertEqual(cmd[cmd.index(name)+1],value)
        self.assertIn('--fo-phase-continuous',cmd);self.assertIn('--ul-lower-band-only',cmd);self.assertIn('--gnb-ul-outcome-diag',cmd)
    def test_unsupported_modes_rejected_before_spawn(self):
        for opts in [['--gnb-chest-freq','1'],['--gnb-ldpc-iterations','16'],['--gnb-ul-outcome-diag','--rlc-poll-stage','rlc-poll-highest-v2-initial'],['--gnb-ldpc-iterations','12']]:
            with patch.object(new.subprocess,'run') as call,self.assertRaises(SystemExit):new.main(['fixture','--dry-run']+opts)
            call.assert_not_called()
    def acceptance(self,mutate=None):
        args=SimpleNamespace(case='final',seconds=1800,direction='dl',congestion='cubic',recovery_cycles=3,gnb_ul_outcome_diag=True,gnb_chest_freq=1,gnb_ldpc_iterations=16)
        result={'name':'final-tcp','full_window':True,'error':None,'protocol':'TCP','direction':'dl','requested_seconds':1800,'congestion':'cubic','streams':1,'receiver_mbps':111.5}
        outcome={'case':'final','cleanup':'owned_supervisors_exited','upf_buffer':'restored_original_getter','measurement':'completed','recovery':{'passed':True,'completed_cycles':3},'gnb_ul_outcome_final':{'passed':True,'cases':{}}}
        for case in ('final','final-g1','final-g2','final-g3'):
            outcome['gnb_ul_outcome_final']['cases'][case]={'verified':True,'case':case,'live':{'state_verified':True,'case':case,'channel_estimator_verification':{'state_verified':True,'observed_native_argument':1},'ldpc_iteration_verification':{'state_verified':True,'requested':16,'observed_config':{'max_ldpc_iterations':16}}},'final':{'snapshot_present':True,'live_identity_verified':True,'case':case}}
        if mutate:mutate(result,outcome,args)
        with patch.object(new,'validate_continuity',return_value={'required':True,'passed':True}):return new.evaluate_acceptance(result,outcome,args,ROOT/'evidence')
    def test_full_required_proofs_pass(self):self.assertTrue(self.acceptance()['acceptance_passed'])
    def test_missing_wrong_or_failed_proof_rejects_keeps_rate(self):
        faults=[lambda r,o,a:o.pop('gnb_ul_outcome_final'),lambda r,o,a:o['gnb_ul_outcome_final']['cases'].pop('final-g2'),lambda r,o,a:o['gnb_ul_outcome_final']['cases']['final-g3']['final'].update(case='final'),lambda r,o,a:o['gnb_ul_outcome_final']['cases']['final']['live'].update(state_verified=False),lambda r,o,a:o['gnb_ul_outcome_final']['cases']['final']['live']['channel_estimator_verification'].update(observed_native_argument=0),lambda r,o,a:o['gnb_ul_outcome_final']['cases']['final']['live']['ldpc_iteration_verification']['observed_config'].update(max_ldpc_iterations=8),lambda r,o,a:r.update(full_window=False),lambda r,o,a:o['recovery'].update(completed_cycles=2)]
        for fault in faults:
            x=self.acceptance(fault);self.assertFalse(x['acceptance_passed']);self.assertEqual(x['receiver_mbps'],111.5)
    def test_under_target_not_accepted(self):
        x=self.acceptance(lambda r,o,a:r.update(receiver_mbps=99.9));self.assertFalse(x['acceptance_passed']);self.assertTrue(x['valid_full_window'])
    def test_final_collection_failure_cannot_skip_cleanup(self):
        text=(A/'run_controlled_case.py').read_text();start=text.index("  if '--gnb-ul-outcome-diag' in a.radio_options:");end=text.index("  if '--ue-private-llr-capture'",start)
        self.assertLess(text.index("outcome['cleanup']='requires_inspection'"),start);self.assertLess(text.index("outcome['upf_buffer']='restored_original_getter'"),start)
        import textwrap
        block=textwrap.dedent(text[start:end]);calls=[]
        def run(*argv):calls.append(argv);raise RuntimeError('missing final')
        env={'a':SimpleNamespace(name='final',radio_options=['--gnb-ul-outcome-diag']),'extra_gnb_cases':['final-g1','final-g2','final-g3'],'outcome':{},'persistent_run':run,'json':json}
        exec(compile(block,'fixture','exec'),env);self.assertEqual(len(calls),4);self.assertFalse(env['outcome']['gnb_ul_outcome_final']['passed'])
    def test_replay_keeps_flags_only_case_duration_change(self):
        # Actual START source mutates only these two indexed arguments.
        m=load('preview_recovery',A/'recovery_probe.py');self.assertIn("args[3]=v['case']; args[args.index('--seconds')+1]=str(v['seconds'])",m.START)
        self.assertNotIn('args.remove',m.START)
        source=(A/'recovery_probe.py').read_text();self.assertLess(source.index("row['ul_outcome_after_recovery']="),source.index('# Each post-outage measurement'))
    def test_completed_long202_continuity_reused(self):
        case='long202';e=ROOT/'evidence';result=json.loads((e/(case+'-tcp')/'result.json').read_text());outcome=json.loads((e/(case+'-control')/'outcome.json').read_text())
        checked=new.validate_continuity(result,outcome,e/(case+'-control'),e/(case+'-tcp'),case,3600,3)
        self.assertTrue(checked['passed'],checked['errors']);self.assertEqual(checked['roles']['gnb']['case'],'long202-g3');self.assertEqual(checked['roles']['ue']['case'],'long202')
if __name__=='__main__':unittest.main()
