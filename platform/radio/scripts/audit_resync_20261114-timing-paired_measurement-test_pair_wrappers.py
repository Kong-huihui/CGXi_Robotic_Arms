"""Dry-run forwarding and acceptance tests; no remote operations."""
from pathlib import Path
import contextlib,importlib.util,io,json,subprocess,sys,types,unittest

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
import run_communication_profile as profile

class Wrappers(unittest.TestCase):
 def dry(self,script,extra=()):
  r=subprocess.run([sys.executable,str(ROOT/script),'paired_fixture','--dry-run',*extra],cwd=ROOT,capture_output=True,text=True)
  return r,json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode==0 else None
 def test_default_and_explicit_zero_identical(self):
  for script in ('run_link_trial.py','run_communication_profile.py'):
   a,x=self.dry(script);b,y=self.dry(script,['--pre-recovery-tcp-seconds','0'])
   self.assertEqual(a.returncode,0,a.stderr);self.assertEqual(b.returncode,0,b.stderr);self.assertEqual(x,y)
   self.assertIn('--verify-gnb-rx-burst',x['arguments']);self.assertIn('--rx-burst-limit',x['arguments'])
   self.assertNotIn('--pre-recovery-tcp-seconds',x['arguments']);self.assertNotIn('--followup-congestion',x['arguments'])
 def test_both_wrappers_forward_paired_options_before_remainder(self):
  for script in ('run_link_trial.py','run_communication_profile.py'):
   r,x=self.dry(script,['--recovery-cycles','3','--pre-recovery-tcp-seconds','60','--followup-congestion','cubic','--followup-congestion','bbr','--gnb-rx-burst-limit','16'])
   self.assertEqual(r.returncode,0,r.stderr);args=x['arguments'];pos=args.index('--radio-options')
   self.assertEqual(args[args.index('--pre-recovery-tcp-seconds')+1],'60')
   self.assertTrue(all(i<pos for i,v in enumerate(args) if v in ('--followup-congestion','--pre-recovery-tcp-seconds')))
   self.assertEqual([args[i+1] for i,v in enumerate(args) if v=='--followup-congestion'],['cubic','bbr'])
   self.assertEqual(args[args.index('--rx-burst-limit')+1],'16')
 def test_reject_invalid_combinations_before_RF(self):
  for script in ('run_link_trial.py','run_communication_profile.py'):
   for extra in (['--pre-recovery-tcp-seconds','60'],['--recovery-cycles','1','--pre-recovery-tcp-seconds','30'],
                 ['--followup-congestion','bbr']*3,['--followup-congestion','reno']):
    with self.subTest(script=script,args=extra):self.assertNotEqual(self.dry(script,extra)[0].returncode,0)
 def test_primary_threshold_never_uses_supplementary_rate(self):
  a=types.SimpleNamespace(case='fixture',seconds=60,direction='dl',congestion='bbr',recovery_cycles=0,
                          pre_recovery_tcp_seconds=0,followup_congestion=['cubic'])
  result={'name':'fixture-tcp','full_window':True,'error':None,'protocol':'TCP','direction':'dl','requested_seconds':60,'congestion':'bbr','streams':1,'receiver_mbps':95}
  outcome={'case':'fixture','cleanup':'owned_supervisors_exited','upf_buffer':'restored_original_getter','measurement':'completed',
           'paired_measurements':{'identity_verified':True,'phases':[{'case':'fixture-followup1-tcp','receiver_mbps':200}]}}
  r=profile.evaluate_acceptance(result,outcome,a,Path('unused'))
  self.assertFalse(r['acceptance_passed']);self.assertFalse(r['supplementary_throughput_used_for_primary_acceptance'])
  result['receiver_mbps']=105;outcome['paired_measurements']['phases'][0]['receiver_mbps']=1
  self.assertTrue(profile.evaluate_acceptance(result,outcome,a,Path('unused'))['acceptance_passed'])
  outcome['paired_measurements']['identity_verified']=False
  self.assertFalse(profile.evaluate_acceptance(result,outcome,a,Path('unused'))['acceptance_passed'])
 def test_reference_default_supported_but_paired_rejected_early(self):
  for flags in (['--gnb-reference','--no-harq-trace','--no-mcs-ceiling'],['--reference-reliable-v2','--no-harq-trace']):
   good,_=self.dry('run_link_trial.py',flags);self.assertEqual(good.returncode,0,good.stderr)
   bad,_=self.dry('run_link_trial.py',[*flags,'--followup-congestion','cubic']);self.assertNotEqual(bad.returncode,0)
   self.assertIn('owned main executables',bad.stderr)

if __name__=='__main__':unittest.main(verbosity=2)
