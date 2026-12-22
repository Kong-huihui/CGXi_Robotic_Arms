import ast,copy,hashlib,importlib.util,json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
import verify_gnb_rx_burst as gate
import run_communication_profile as profile

class TwoPhase(unittest.TestCase):
 def test_wait_for_mapping_field_and_timeout(self):
  with tempfile.TemporaryDirectory() as tmp:
   work=Path(tmp);p=work/'manifest.json';p.write_text('{')
   ticks=[0]
   def clock():return ticks[0]
   def ready(delay):
    ticks[0]+=delay
    if ticks[0]>.15:p.write_text(json.dumps({'mapped_libraries':{'/actual.so':'f'*64}}))
   with patch.object(gate.time,'monotonic',clock),patch.object(gate.time,'sleep',ready):
    m,digest=gate.read_live_manifest(work)
    self.assertTrue(m['mapped_libraries']);self.assertEqual(digest,gate.sha(p));self.assertLess(ticks[0],1)
   p.write_text(json.dumps({'mapped_libraries':{}}));ticks[0]=0
   with patch.object(gate.time,'monotonic',clock),patch.object(gate.time,'sleep',lambda d:ticks.__setitem__(0,ticks[0]+d)):
    with self.assertRaisesRegex(ValueError,'Timed out'):gate.read_live_manifest(work,timeout=.25)
   self.assertAlmostEqual(ticks[0],.25)

 def test_independent_final_size_bound(self):
  self.assertEqual(gate.MAX_LOG_BYTES,64*1024*1024)
  self.assertEqual(gate.MAX_FINAL_LOG_BYTES,512*1024*1024)
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();work,files,m,live=self.fixture(root)
   # Scaled fixture exercises final>pre while preserving the exact live prefix.
   with patch.object(gate,'FILES',files),patch.object(gate,'MAX_LOG_BYTES',8),patch.object(gate,'MAX_FINAL_LOG_BYTES',100):
    self.assertTrue(gate.verify_after_stop(root,work,m,16,live)['verified'])
    with patch.object(gate,'MAX_FINAL_LOG_BYTES',16):
     with self.assertRaisesRegex(ValueError,'excessive'):gate.verify_after_stop(root,work,m,16,live)

 def test_only_absence_can_defer(self):
  for n in (8,16,32):
   x=gate.verify_log('ordinary startup\n',n,True)
   self.assertFalse(x['verified']);self.assertEqual(x['status'],'pending_final_init')
   for bad in ['DPDKRF_POLL_CONF','DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit='+str(n),
     'DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=17\n','DPDKRF_POLL_CONFIG bad\n',
     (f'DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit={n}\n')*2,
     'DPDKRF_POLL_DIAG samples=1\n','Invalid DPDKRF_RX_BURST_LIMIT\n']:
    self.assertEqual(gate.verify_log(bad,n,True)['status'],'failed')
  self.assertTrue(gate.verify_log('',64,True)['verified'])

 def fixture(self,root):
  work=root/'private/case16';work.mkdir(parents=True)
  files={}
  for rel in gate.FILES:
   p=root/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(rel.encode());files[rel]=gate.sha(p)
  manifest={'role':'gnb','env':{'DPDKRF_RX_BURST_LIMIT':'16','DPDKRF_PACKET_LEAD':'64','DPDKRF_RX_CORE':'4','DPDKRF_GNB_SISO_COPY_MODE':'both'},
   'command':['taskset','-c','8-15',str(root/'ran/build-dpdkrf/nr-softmodem'),'-O',str(work/'run.conf')],
   'files':{str(root/r):v for r,v in files.items()}}
  log=work/'radio.log';log.write_bytes(b'startup\n');s=log.stat()
  with patch.object(gate,'FILES',files):bound=gate.launch_binding(root,work,manifest,16)
  bound.update(pid=987654321,start_ticks=123,log_identity=[s.st_dev,s.st_ino]);manifest['gnb_rx_burst']=bound
  (work/'manifest.json').write_text(json.dumps(manifest))
  live={**gate.verify_log('startup\n',16,True),'live_binding_verified':True,'actual_environment_verified':True,'runtime_driver_mapping_verified':True,
   'case':work.name,'pid':bound['pid'],'start_ticks':123,'launch_binding':copy.deepcopy(bound),'helper_sha256':gate.sha(Path(gate.__file__)),
   'manifest_sha256':gate.sha(work/'manifest.json'),'log_identity':bound['log_identity'],
   'captured_log_bytes':8,'captured_log_sha256':hashlib.sha256(b'startup\n').hexdigest()}
  log.write_bytes(b'startup\nDPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=16\n')
  return work,files,manifest,live

 def test_final_and_faults(self):
  for fault in [None,'missing','wrong','duplicate','partial','prefix','inode','manifest','source','livepid','livemissing','alive']:
   with self.subTest(fault=fault),tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp).resolve();work,files,m,live=self.fixture(root);log=work/'radio.log'
    if fault=='missing':log.write_bytes(b'startup\n')
    if fault=='wrong':log.write_bytes(b'startup\nDPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=32\n')
    if fault=='duplicate':log.write_bytes(log.read_bytes()+b'DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=16\n')
    if fault=='partial':log.write_bytes(log.read_bytes().rstrip(b'\n'))
    if fault=='prefix':log.write_bytes(b'changed\n'+log.read_bytes()[8:])
    if fault=='inode':live['log_identity']=[0,0]
    if fault=='manifest':(work/'manifest.json').write_text('{}')
    if fault=='source':(root/next(iter(files))).write_bytes(b'changed')
    if fault=='livepid':live['pid']+=1
    if fault=='livemissing':live['live_binding_verified']=False
    oldexists=Path.exists;oldread=Path.read_text
    def exists(p):return True if fault=='alive' and str(p).replace('\\','/')=='/proc/987654321' else oldexists(p)
    def read(p,*a,**k):return '1 (radio) '+' '.join(['S']+['0']*18+['123']) if fault=='alive' and str(p).replace('\\','/').endswith('/proc/987654321/stat') else oldread(p,*a,**k)
    with patch.object(gate,'FILES',files),patch.object(Path,'exists',exists),patch.object(Path,'read_text',read):
     try:r=gate.verify_after_stop(root,work,m,16,live)
     except ValueError:
      self.assertIsNotNone(fault)
     else:self.assertEqual(r['verified'],fault is None)

 def test_profile_requires_all_cases(self):
  args=SimpleNamespace(case='case16',seconds=60,direction='dl',congestion='cubic',recovery_cycles=1,gnb_rx_burst_limit=16)
  result={'full_window':True,'error':None,'protocol':'TCP','direction':'dl','name':'case16-tcp','requested_seconds':60,'congestion':'cubic','streams':1,'receiver_mbps':120}
  outcome={'cleanup':'owned_supervisors_exited','upf_buffer':'restored_original_getter','case':'case16','measurement':'completed','recovery':{'passed':True,'completed_cycles':1}}
  proof=lambda c:dict(case=c,limit=16,verified=True,phase='after_stop',log_prefix_verified=True,same_generation_stopped=True,live_binding_verified=True)
  with patch.object(profile,'validate_continuity',return_value={'required':False,'passed':True}):
   self.assertFalse(profile.evaluate_acceptance(result,outcome,args,ROOT)['acceptance_passed'])
   outcome['gnb_rx_burst_final']={'limit':16,'passed':True,'cases':{'case16':proof('case16')}}
   self.assertFalse(profile.evaluate_acceptance(result,outcome,args,ROOT)['acceptance_passed'])
   outcome['gnb_rx_burst_final']['cases']['case16-g1']=proof('case16-g1')
   self.assertTrue(profile.evaluate_acceptance(result,outcome,args,ROOT)['acceptance_passed'])
   outcome['gnb_rx_burst_final']['cases']['case16-g1']['same_generation_stopped']=False
   self.assertFalse(profile.evaluate_acceptance(result,outcome,args,ROOT)['acceptance_passed'])

 def test_real_platform_and_recovery_pending_expressions(self):
  for name in ['platform_control.py','recovery_probe.py']:
   tree=ast.parse((ROOT/name).read_text(encoding='utf8'))
   expr=next(n.value for n in ast.walk(tree) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='pending' for t in n.targets))
   compiled=compile(ast.Expression(expr),name,'eval')
   for limit in (16,64):
    valid={'status':'pending_final_init','final_verification_required':True,'live_binding_verified':True}
    self.assertEqual(eval(compiled,{'a':SimpleNamespace(rx_burst_limit=limit),'limit':limit,'burst':valid}),limit==16)
    for key in valid:
     bad={**valid,key:False}
     self.assertFalse(eval(compiled,{'a':SimpleNamespace(rx_burst_limit=limit),'limit':limit,'burst':bad}))

if __name__=='__main__':unittest.main(verbosity=2)
