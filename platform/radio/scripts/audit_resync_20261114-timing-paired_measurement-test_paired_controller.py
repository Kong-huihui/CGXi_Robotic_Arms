"""Run the real top-level controller with fake SSH/RF/measurement operations."""
import contextlib,importlib.util,io,json,os,runpy,sys,tempfile,time,types,unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[3]
REAL_RUN=runpy.run_path

class Controller(unittest.TestCase):
 def exercise(self,extra=(),fault=None):
  calls=[];clients=[];name='fixture203';base=['--measure-seconds','60','--congestion','bbr','--upf-buffer','--thread-profile','rlc6']
  ns=time.time_ns()
  class Channel:
   def settimeout(self,*x):pass
  class Pipe:
   channel=Channel()
   def write(self,line):self.request=json.loads(line)
   def flush(self):pass
   def readline(self):
    req=self.request;cmd=req['command'];calls.append(('remote',cmd))
    data=str(ns) if 'time.time_ns()' in cmd else json.dumps({'actual_effective':8388608}) if '--apply' in cmd else '{}'
    if '--after-stop' in cmd:
     case=cmd.split('verify_gnb_rx_burst.py ',1)[1].split()[0]
     data=json.dumps({'verified':fault!='burst_final','case':case,'limit':16,'phase':'after_stop',
       'same_generation_stopped':True,'log_prefix_verified':True,'live_binding_verified':True})
    return json.dumps({'exit':0,'stdout':data,'stderr':''})+'\n'
  class Client:
   def __init__(self):self.closed=False;clients.append(self)
   def get_transport(self):return self
   def set_keepalive(self,*x):pass
   def exec_command(self,*x,**kw):p=Pipe();return p,p,p
   def close(self):self.closed=True
  remote=types.ModuleType('remote_ops');remote.connect=lambda role:Client();remote.credentials=lambda:{'gnb':('h','u','fake-secret'),'ue':('h','u','fake-secret')}
  def option(args,key,default=None):return args[args.index(key)+1] if key in args else default
  def shot(role,session):
   n=int(session.rsplit('-g',1)[1]) if '-g' in session else 0
   user='yuzhuo' if role=='gnb' else 'kong'
   return {'role':role,'case':session,'pid':100+n if role=='gnb' else 300,'process_start_ticks':1000+n if role=='gnb' else 3000,
    'exe':f'/home/{user}/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/'+('nr-softmodem' if role=='gnb' else 'nr-uesoftmodem'),
    'exe_sha256':('b' if role=='gnb' else 'e')*64,'boot_id':'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'}
  def invoked(path,run_name):
   script=Path(path).name;args=sys.argv[1:];calls.append((script,list(args)))
   if script=='platform_control.py':return
   self.assertEqual(script,'measure_throughput.py')
   if fault=='followup_exception' and 'followup' in args[0]:raise RuntimeError('injected measurement failure')
   session=option(args,'--radio-session');gnb=option(args,'--gnb-radio-session',session)
   shots={r:shot(r,s) for r,s in [('gnb',gnb),('ue',session)]}
   result={'name':args[0],'requested_seconds':int(option(args,'--seconds')),'congestion':option(args,'--congestion'),
     'streams':int(option(args,'--streams')),'direction':option(args,'--direction'),'protocol':'TCP','full_window':True,'error':None,'receiver_mbps':55,
     'transport_before':{'radio_threads':shots},'transport_after':{'radio_threads':json.loads(json.dumps(shots))}}
   if fault=='ue_drift' and '-recovery2-' in args[0]:
    result['transport_before']['radio_threads']['ue']['pid']=301;result['transport_after']['radio_threads']['ue']['pid']=301
   if fault=='during_primary' and args[0]==name+'-tcp':result['transport_after']['radio_threads']['gnb']['process_start_ticks']+=1
   if fault=='followup_samecase_drift' and 'followup' in args[0]:
    result['transport_before']['radio_threads']['gnb']['pid']=999;result['transport_after']['radio_threads']['gnb']['pid']=999
   if fault=='followup_short' and 'followup' in args[0]:result['full_window']=False
   if fault=='default_no_snapshot':result={}
   out=Path('evidence')/args[0];out.mkdir(parents=True);(out/'result.json').write_text(json.dumps(result))
  recovery=types.ModuleType('recovery_probe')
  def cycles(run,invoke,case,count,outage,profiles,extra_cases,outcome):
   calls.append(('recovery_start',count))
   for i in range(1,count+1):
    current=case+'-g'+str(i);extra_cases.append(current)
    invoke('measure_throughput.py',[case+'-recovery'+str(i)+'-tcp','--seconds','20','--streams','1','--congestion','bbr',
      '--direction','dl','--radio-session',case,'--gnb-radio-session',current])
   outcome['recovery']={'passed':True,'completed_cycles':count};return current
  recovery.run_cycles=cycles;recovery.stop_gnb=lambda run,case:calls.append(('stop_gnb',case))
  with tempfile.TemporaryDirectory() as temp:
   cwd=Path.cwd();os.chdir(temp);error=None
   try:
    with patch.dict(sys.modules,{'remote_ops':remote,'recovery_probe':recovery}),patch.object(sys,'argv',['run_controlled_case.py',name,*base,*extra]),patch.object(runpy,'run_path',invoked),patch.object(time,'sleep',lambda n:None),contextlib.redirect_stdout(io.StringIO()):
     try:REAL_RUN(str(ROOT/'run_controlled_case.py'),run_name='__main__')
     except BaseException as exc:error=exc
    outcome=json.loads((Path('evidence')/(name+'-control')/'outcome.json').read_text())
   finally:os.chdir(cwd)
  self.assertTrue(all(x.closed for x in clients));return calls,outcome,error

 def test_order_routes_duration_and_no_stitching(self):
  calls,out,error=self.exercise(['--recovery-cycles','3','--pre-recovery-tcp-seconds','60','--followup-congestion','cubic'])
  self.assertIsNone(error);measure=[args for script,args in calls if script=='measure_throughput.py']
  self.assertEqual([x[0] for x in measure],['fixture203-before-outage-tcp','fixture203-recovery1-tcp','fixture203-recovery2-tcp','fixture203-recovery3-tcp','fixture203-tcp','fixture203-followup1-tcp'])
  self.assertNotIn('--gnb-radio-session',measure[0])
  self.assertEqual([x[x.index('--gnb-radio-session')+1] for x in measure[1:]],['fixture203-g1','fixture203-g2','fixture203-g3','fixture203-g3','fixture203-g3'])
  start=next(args for script,args in calls if script=='platform_control.py' and args[0]=='start')
  self.assertEqual(start[start.index('--seconds')+1],'1200');self.assertEqual(measure[-1][measure[-1].index('--seconds')+1],'60')
  self.assertEqual(measure[-1][measure[-1].index('--congestion')+1],'cubic')
  self.assertTrue(out['paired_measurements']['identity_verified']);self.assertEqual(out['cleanup'],'owned_supervisors_exited')
  self.assertEqual(sum(x['primary'] for x in out['paired_measurements']['phases']),1)

 def test_default_old_path_does_not_require_new_snapshots(self):
  calls,out,error=self.exercise(fault='default_no_snapshot');self.assertIsNone(error);self.assertNotIn('paired_measurements',out)
  measure=[x for script,x in calls if script=='measure_throughput.py'];self.assertEqual(len(measure),1)
  start=next(x for script,x in calls if script=='platform_control.py' and x[0]=='start');self.assertEqual(start[start.index('--seconds')+1],'240')

 def test_burst_final_after_all_cleanup_and_all_cases(self):
  for fault in (None,'burst_final','followup_exception'):
   calls,out,error=self.exercise(['--recovery-cycles','3','--followup-congestion','cubic',
     '--radio-options','--verify-gnb-rx-burst','--rx-burst-limit','16'],fault)
   finals=[(i,cmd) for i,(script,cmd) in enumerate(calls) if script=='remote' and '--after-stop' in cmd]
   self.assertEqual(len(finals),4)
   laststop=max(i for i,(script,args) in enumerate(calls) if script=='stop_gnb' or (script=='platform_control.py' and args[0]=='stop'))
   self.assertTrue(all(i>laststop for i,cmd in finals))
   self.assertEqual(set(out['gnb_rx_burst_final']['cases']),{'fixture203','fixture203-g1','fixture203-g2','fixture203-g3'})
   self.assertEqual(out['gnb_rx_burst_final']['passed'],fault!='burst_final')
   self.assertEqual(out['cleanup'],'owned_supervisors_exited')

 def test_followup_without_recovery_and_two_algorithms(self):
  calls,out,error=self.exercise(['--followup-congestion','cubic','--followup-congestion','bbr']);self.assertIsNone(error)
  measures=[x for script,x in calls if script=='measure_throughput.py'];self.assertEqual(len(measures),3)
  self.assertTrue(all('--gnb-radio-session' not in x for x in measures))
  self.assertEqual(len(out['paired_measurements']['identities']),2)

 def test_identity_and_execution_failures_cleanup(self):
  for fault in ('ue_drift','during_primary','followup_samecase_drift','followup_exception','followup_short'):
   with self.subTest(fault=fault):
    calls,out,error=self.exercise(['--recovery-cycles','3','--pre-recovery-tcp-seconds','20','--followup-congestion','cubic'],fault)
    self.assertIsNotNone(error);self.assertEqual(out['cleanup'],'owned_supervisors_exited');self.assertEqual(out['upf_buffer'],'restored_original_getter')
    self.assertFalse(out['paired_measurements']['identity_verified']);self.assertIn('failure',out)
    self.assertTrue(any(script=='platform_control.py' and args[0]=='stop' for script,args in calls))
    self.assertTrue(any(script=='remote' and '--restore' in cmd for script,cmd in calls))
    if fault.startswith('followup'):self.assertEqual(out['measurement'],'completed')

if __name__=='__main__':unittest.main(verbosity=2)
