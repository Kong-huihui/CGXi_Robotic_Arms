import argparse,ast,contextlib,copy,hashlib,importlib.util,io,json,sys,tempfile,unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
def load(name,path):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
util=load('table_test_util',ROOT/'audit_validity_20261114/gnb_chest_preview/test_preview.py');util.HERE=HERE
def helper():return load('table_fixture',HERE/'ul_mcs_table_guard.py')
def fixture():return (ROOT/'private_snapshots/recent/ulbbr236/ue/radio.log').read_bytes()
def candidate_fixture():return fixture().replace(b'<mcs-Table><qam256/></mcs-Table>',b'')
UL=b'UE 1234: ulsch_rounds 1/0/0/0, ulsch_errors 0, ulsch_DTX 0, BLER 0.0 MCS (0) 1 (Qm 2 deltaMCS 0 dB) NPRB 135\n'
class Tests(unittest.TestCase):
 def test_config_scope_default_and_ambiguities(self):
  m=helper();old=(ROOT/'private_snapshots/rf_channel_plan/gnb-273-nea2.conf').read_text();self.assertEqual(m.configure(old,False),old)
  new=m.configure(old,True);self.assertEqual(m.value(new),1);self.assertEqual(new.replace('\n  force_UL256qam_off = 1;','',1),old)
  for bad in (old+old,old+'force_UL256qam_off=1;',new,old.replace('min_rxtxtime = 6;','min_rxtxtime = 6; force_UL256qam_off=0;'),old.replace('min_rxtxtime = 6;','nested={min_rxtxtime=6;};')):
   with self.subTest(bad=bad[:30]),self.assertRaises(AssertionError):m.configure(bad,True)
  for bad in (new.replace('force_UL256qam_off = 1;','force_UL256qam_off = 0;'),new.replace('force_UL256qam_off = 1;','nested={force_UL256qam_off = 1;};'),new+'force_UL256qam_off=1;'):
   with self.assertRaises(AssertionError):m.value(bad)

 def test_real_rrc_negative_and_complete_table0_fixture(self):
  m=helper()
  with self.assertRaises(AssertionError):m.ue_rrc(fixture())
  good=candidate_fixture();proof=m.ue_rrc(good);self.assertEqual(proof['received_cell_group_records'],3)
  bads=[b'no qam256 anywhere',good+ b'<CellGroupConfig>',good.replace(b'<firstActiveUplinkBWP-Id>0',b'<firstActiveUplinkBWP-Id>1'),good.replace(b'<resourceAllocationType1/>',b'<resourceAllocationType0/>'),good.replace(b'Generating RRCReconfigurationComplete',b'not complete'),good.replace(b'Applying CellGroupConfig from gNodeB',b'not applied'),good.replace(b'<maxRank>1',b'<maxRank>2'),good.replace(b'<pusch-Config>',b'<pusch-Config><release/>'),good.replace(b'<txConfig><codebook/></txConfig>',b'<txConfig><codebook/></txConfig><mcs-Table><qam64LowSE/></mcs-Table>')]
  # Reject a release together with setup too, not only a missing setup.
  for bad in bads:
   with self.assertRaises((AssertionError,ET.ParseError,UnicodeDecodeError)):m.ue_rrc(bad)
  self.assertTrue(m.ue_rrc(good+b'\n<RadioBearerConfig><drb-ToAddModList/></RadioBearerConfig>\n')['state_verified'])

 def test_ul_only_positive_and_live_new_row(self):
  m=helper();self.assertEqual(m.gnb_tables(UL)['actual_ul_table'],0)
  for bad in (UL.replace(b'MCS (0)',b'MCS (1)'),UL[:-1],UL.replace(b'ulsch_rounds',b'dlsch_rounds'),b'no rows',UL.replace(b'Qm 2',b'Qm 8')):
   with self.assertRaises(AssertionError):m.gnb_tables(bad)
  with tempfile.TemporaryDirectory() as td:
   log=Path(td)/'radio.log';log.write_bytes(b'prefix\n');identity=m.ident(log.stat())
   with patch.object(m.time,'sleep',side_effect=lambda unused:log.write_bytes(b'prefix\n'+UL)):
    raw,proof=m.post_pdu_gnb_row(log,b'prefix\n',identity)
   self.assertEqual(proof['new_periodic_records'],1);self.assertEqual(raw,b'prefix\n'+UL)
   with patch.object(m.time,'monotonic',side_effect=[0,5]):
    with self.assertRaises(AssertionError):m.post_pdu_gnb_row(log,raw,identity)

 def test_bound_config_and_tamper(self):
  m=helper()
  with tempfile.TemporaryDirectory() as td:
   root=Path(td).resolve();m.ROOTS['gnb']=root;work=root/'private'/'fixture';work.mkdir(parents=True)
   exe=root/'ran/build-dpdkrf/nr-softmodem';exe.parent.mkdir(parents=True);exe.write_bytes(b'exe');m.MAIN_SHA['gnb']=m.sha(exe)
   m.NATIVE={'loader.c':hashlib.sha256(b'source').hexdigest()};(root/'ran/loader.c').write_bytes(b'source')
   cfg=work/'run.conf';cfg.write_text(m.configure((ROOT/'private_snapshots/rf_channel_plan/gnb-273-nea2.conf').read_text(),True))
   manifest={'role':'gnb','experiment_options':{'force_ul_64qam':True},'command':['taskset','-c','8-15',str(exe),'-O',str(cfg)],'files':{str(exe):m.sha(exe),str(cfg):m.sha(cfg)}}
   self.assertEqual(m.bind(root,work,manifest)['force_UL256qam_off'],1)
   for key in ('nooption','configsha','mainsha','wrongO','override','source'):
    mm=copy.deepcopy(manifest)
    if key=='nooption':mm['experiment_options']['force_ul_64qam']=False
    if key=='configsha':mm['files'][str(cfg)]='bad'
    if key=='mainsha':mm['files'][str(exe)]='bad'
    if key=='wrongO':mm['command'][-1]='wrong.conf'
    if key=='override':mm['command']+=['--gNBs.[0].force_UL256qam_off','0']
    if key=='source':(root/'ran/loader.c').write_bytes(b'foreign')
    with self.assertRaises(AssertionError):m.bind(root,work,mm)

 def test_defaults_and_single_generation_guards(self):
  base=util.BASE+['--pdcp-reordering-ms','100']
  old=util.dry(ROOT/'run_link_trial.py',base);new=util.dry(HERE/'run_link_trial.py',base)
  self.assertEqual((old.returncode,new.returncode),(0,0),(old.stderr,new.stderr));self.assertEqual(json.loads(old.stdout),json.loads(new.stdout))
  good=util.dry(HERE/'run_link_trial.py',base+['--force-ul-64qam']);self.assertEqual(good.returncode,0,good.stderr)
  obj=json.loads(good.stdout);obj['arguments'].remove('--force-ul-64qam');self.assertEqual(obj,json.loads(old.stdout))
  for flags in (['--recovery-cycles','1'],['--followup-congestion','bbr'],['--gnb-reference'],['--private-llr-capture'],['--prach-capture'],['--iq-diagnostics']):
   self.assertNotEqual(util.dry(HERE/'run_link_trial.py',base+['--force-ul-64qam']+flags).returncode,0)
  for name in ('radio_session.py','platform_control.py','run_link_trial.py'):
   parser=util.parser(name);argv={'radio_session.py':['gnb','fixture'],'platform_control.py':['start','fixture'],'run_link_trial.py':['fixture']}[name]
   self.assertFalse(parser.parse_args(argv).force_ul_64qam);self.assertTrue(parser.parse_args(argv+['--force-ul-64qam']).force_ul_64qam)

 def test_cold_log_identity_and_prefix(self):
  m=helper()
  with tempfile.TemporaryDirectory() as td:
   root=Path(td).resolve();work=root/'private'/'fixture';work.mkdir(parents=True);log=work/'radio.log';raw=candidate_fixture();log.write_bytes(raw)
   bound={'mode':'test','case':'fixture'};manifest={'ul_mcs_table':bound};m.bind=lambda *args:bound
   live={'state_verified':True,'case':'fixture','role':'ue','binding':bound,'identity':{'pid':2147483646,'start_ticks':1},'log_identity':m.ident(log.stat()),'prefix_bytes':len(raw),'prefix_sha256':hashlib.sha256(raw).hexdigest()}
   self.assertTrue(m.ue_final(root,work,manifest,live)['verified'])
   for key in ('case','inode','prefix','binding','rrc'):
    item=copy.deepcopy(live)
    if key=='case':item['case']='other'
    if key=='inode':item['log_identity']=[0,0]
    if key=='prefix':item['prefix_sha256']='bad'
    if key=='binding':item['binding']={}
    if key=='rrc':log.write_bytes(raw+b'\n<CellGroupConfig>')
    with self.assertRaises(AssertionError):m.ue_final(root,work,manifest,item)

 def test_root_hashes_and_syntax(self):
  for name,proof in json.loads((HERE/'file-manifest.json').read_text()).items():
   compile((HERE/name).read_text(),name,'exec')
   if proof['baseline_sha256']:self.assertEqual(hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),proof['baseline_sha256'])
   else:self.assertFalse((ROOT/name).exists())

 def test_cold_rejects_same_live_generation(self):
  m=helper()
  with tempfile.TemporaryDirectory() as td:
   root=Path(td).resolve();work=root/'private'/'fixture';work.mkdir(parents=True)
   raw=candidate_fixture();log=work/'radio.log';log.write_bytes(raw)
   bound={'case':'fixture'};manifest={'ul_mcs_table':bound};m.bind=lambda *unused:bound
   live={'state_verified':True,'case':'fixture','role':'ue','binding':bound,
         'identity':{'pid':2147483646,'start_ticks':123},'log_identity':m.ident(log.stat()),
         'prefix_bytes':len(raw),'prefix_sha256':hashlib.sha256(raw).hexdigest()}
   original=Path.exists
   with patch.object(Path,'exists',lambda p:True if str(p).replace('\\','/').endswith('/proc/2147483646') else original(p)),patch.object(m,'ticks',return_value=123):
    with self.assertRaisesRegex(AssertionError,'still alive'):m.ue_final(root,work,manifest,live)

 def test_profile_requires_corresponding_live_and_cold_table_proofs(self):
  m=load('table_profile_fixture',HERE/'run_communication_profile.py');case='quick238_20261118'
  result=json.loads((ROOT/'evidence'/(case+'-tcp')/'result.json').read_text())
  outcome=json.loads((ROOT/'evidence'/(case+'-control')/'outcome.json').read_text())
  args=argparse.Namespace(case=case,seconds=60,direction='ul',congestion='bbr',recovery_cycles=0,
                         gnb_ul_outcome_diag=True,force_ul_64qam=True)
  hs=hashlib.sha256((HERE/'ul_mcs_table_guard.py').read_bytes()).hexdigest()
  binding={'case':case,'role':'gnb','helper_sha256':hs,'force_UL256qam_off':1}
  proof=outcome['gnb_ul_outcome_final']['cases'][case]
  proof['live']['ul_mcs_table_verification']={'state_verified':True,'binding':binding,'observed':{'actual_ul_table':0}}
  proof['final']['ul_mcs_table_verification']={'verified':True,'binding':binding,'observed':{'actual_ul_table':0}}
  outcome['ue_ul_table_final']={'verified':True,'case':case,'role':'ue','phase':'after_stop',
    'same_generation_stopped':True,'log_prefix_verified':True,'observed':{'native_default_table':0},
    'binding':{'case':case,'role':'ue','helper_sha256':hs}}
  def evaluate(o):return m.evaluate_acceptance(result,o,args,ROOT/'evidence')
  self.assertTrue(evaluate(outcome)['acceptance_passed'])
  for change in ('missingUE','wrongUEcase','wrongUErole','badhelper','liveUE','badprefix','wrongUEtable','missingGNB','wrongGNBtable','mismatchedBinding','falseGNBcold'):
   o=copy.deepcopy(outcome);g=o['gnb_ul_outcome_final']['cases'][case]
   if change=='missingUE':o.pop('ue_ul_table_final')
   elif change=='wrongUEcase':o['ue_ul_table_final']['case']='foreign'
   elif change=='wrongUErole':o['ue_ul_table_final']['role']='gnb'
   elif change=='badhelper':o['ue_ul_table_final']['binding']['helper_sha256']='wrong'
   elif change=='liveUE':o['ue_ul_table_final']['same_generation_stopped']=False
   elif change=='badprefix':o['ue_ul_table_final']['log_prefix_verified']=False
   elif change=='wrongUEtable':o['ue_ul_table_final']['observed']['native_default_table']=1
   elif change=='missingGNB':g['live'].pop('ul_mcs_table_verification')
   elif change=='wrongGNBtable':g['live']['ul_mcs_table_verification']['observed']['actual_ul_table']=1
   elif change=='mismatchedBinding':g['final']['ul_mcs_table_verification']['binding']={'case':'foreign'}
   elif change=='falseGNBcold':g['final']['ul_mcs_table_verification']['verified']=False
   with self.subTest(change=change):self.assertFalse(evaluate(o)['acceptance_passed'])

 def test_profile_actual_command_forwarding(self):
  m=load('table_profile_forward',HERE/'run_communication_profile.py')
  argv=['tablefixture','--direction','ul','--seconds','60','--gnb-ul-outcome-diag',
        '--ue-sync-iq-gain2','--prach-linear-amp','128','--force-ul-64qam','--dry-run']
  with patch.object(m.subprocess,'run',return_value=argparse.Namespace(returncode=0)) as called:
   self.assertEqual(m.main(argv),0)
  command=called.call_args.args[0]
  self.assertEqual(command.count('--force-ul-64qam'),1)
  self.assertEqual(command[command.index('--direction')+1],'ul')
  self.assertIn('--gnb-ul-outcome-diag',command)
  for name in ('platform_control.py','run_link_trial.py','radio_session.py','run_controlled_case.py'):
   compile((HERE/name).read_text(),name,'exec')
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (HERE/'test-results.json').write_text(json.dumps({'groups':result.testsRun,'passed':result.wasSuccessful(),'failures':len(result.failures),'errors':len(result.errors),'scope':'Local fixtures only; no RF or own-host runtime verification'},indent=2)+'\n')
 raise SystemExit(not result.wasSuccessful())
