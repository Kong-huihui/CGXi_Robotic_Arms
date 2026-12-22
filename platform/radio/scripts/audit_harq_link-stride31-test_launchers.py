"""Offline tests; mock every remote call and never launch a radio process."""
import contextlib,io,json,runpy,sys,types,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from verify_harq_stride import verify,SITES
def lines(role,stride=31):
 return '\n'.join(f'HARQ_LINK_STATUS site={site} state=ready sample_stride={stride} sample_offset=0 cpu={6 if role=="gnb" else 12} policy=0 affinity_rc=0 nice_rc=0 nice=19'for site in sorted(SITES[role]))
class Tests(unittest.TestCase):
 def test_all_ready(self):
  for role in SITES:
   for stride in (31,128):self.assertTrue(verify(lines(role,stride),role,stride)['verified'])
 def test_wrong_stride_and_missing(self):
  self.assertFalse(verify(lines('ue',128),'ue',31)['verified'])
  self.assertFalse(verify(lines('ue').splitlines()[0],'ue',31)['verified'])
 def test_legacy_explicit_only(self):
  text=lines('gnb',128).replace('sample_stride=128 sample_offset=0 ','')
  self.assertFalse(verify(text,'gnb',128)['verified'])
  self.assertTrue(verify(text,'gnb',128,True)['verified'])
  self.assertFalse(verify(text,'gnb',31,True)['verified'])
 def test_disabled_and_mixed(self):
  self.assertFalse(verify(lines('gnb')+'\nHARQ_LINK_STATUS site=GNB_PHY state=disabled_invalid_stride','gnb',31)['verified'])
  self.assertFalse(verify(lines('gnb')+'\n'+lines('gnb',128).replace('state=ready','state=running'),'gnb',31)['verified'])
 def test_scheduling(self):
  self.assertFalse(verify(lines('ue').replace('cpu=12','cpu=3'),'ue',31)['verified'])
 def simulate(self,options):
  commands=[]
  def fake(role,cmd,timeout=30):
   commands.append((role,cmd))
   if 'test ! -e ' in cmd:out='NEW\n'
   elif cmd.startswith('nohup '):out='12345\n'
   elif cmd.startswith('ip -o -4 addr'):
    out='' if not any('nohup ' in c for r,c in commands[:-1]) else 'inet 10.45.0.44/24 scope global oaitun_ue1\n'
   elif 'verify_ue_control.py' in cmd:out='{"state_verified":true}'
   elif 'verify_harq_stride.py' in cmd:out='{"verified":true}'
   else:out=''
   return {'exit':0,'stdout':out}
  module=types.ModuleType('remote_ops');module.run=fake
  argv=['platform_control.py','start','offlinecheck','--driver','rebuilt','--ue-control-reliable',*options]
  with patch.dict(sys.modules,{'remote_ops':module}),patch.object(sys,'argv',argv),patch('time.sleep'),contextlib.redirect_stdout(io.StringIO()):
   runpy.run_path(str(ROOT/'platform_control.py'),run_name='__main__')
  return commands
 def test_forwarding_and_default_command(self):
  base=self.simulate(['--harq-link-diag'])
  selected=self.simulate(['--harq-link-diag','--harq-link-stride','31','--ue-wide-cpus','--ue-worker-profile','e6','--ue-ldpc-iterations','12'])
  for role in ('gnb','ue'):
   plain=next(c for r,c in base if r==role and c.startswith('nohup '))
   changed=next(c for r,c in selected if r==role and c.startswith('nohup '))
   self.assertNotIn('--harq-link-stride',plain)
   self.assertIn('--harq-link-stride 31',changed)
   self.assertTrue(any('verify_harq_stride.py '+role+' offlinecheck 31' in c for r,c in selected if r==role))
  ue=next(c for r,c in selected if r=='ue' and c.startswith('nohup '))
  self.assertIn('--ue-worker-profile e6',ue);self.assertIn('--ue-ldpc-iterations 12',ue)
 def test_invalid_cli_does_not_connect(self):
  module=types.ModuleType('remote_ops')
  module.run=lambda *a,**kw:self.fail('Invalid CLI reached remote connection')
  for options in (['--harq-link-stride','31'],['--harq-link-diag','--harq-link-stride','31','--ue-pipeline-variant','p5','--dpdk-haswell','--min-rxtxtime','8']):
   with patch.dict(sys.modules,{'remote_ops':module}),patch.object(sys,'argv',['platform_control.py','start','offlinecheck','--driver','rebuilt','--ue-control-reliable',*options]),self.assertRaises(AssertionError):
    runpy.run_path(str(ROOT/'platform_control.py'),run_name='__main__')
if __name__=='__main__':
 suite=unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
 result=unittest.TextTestRunner(verbosity=2).run(suite)
 (Path(__file__).parent/'launcher-test-result.json').write_text(json.dumps({'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'success':result.wasSuccessful(),'no_remote_calls':True},indent=2)+'\n')
 raise SystemExit(not result.wasSuccessful())
