import argparse,ast,contextlib,copy,hashlib,importlib.util,io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT))
def load(name,path):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
util=load('bler_util',ROOT/'audit_validity_20261114/gnb_chest_preview/test_preview.py');util.HERE=HERE
def helper():return load('bler_gate_fixture',HERE/'gnb_ul_outcome_diag.py')
def config():return (ROOT/'private_snapshots/rf_channel_plan/gnb-273-nea2.conf').read_text(encoding='utf8')
def effective(v):return dict(ul_bler_target_lower=v,ul_bler_target_upper=0.15,ul_min_mcs=0,ul_max_mcs=28,ul_harq_round_max=4)

class Tests(unittest.TestCase):
 def test_parser_default_and_forward(self):
  for name,base in [('radio_session.py',['gnb','fixture']),('platform_control.py',['start','fixture']),('run_link_trial.py',['fixture'])]:
   p=util.parser(name);self.assertIsNone(p.parse_args(base).ul_bler_target_lower)
   for v in (.05,.11):self.assertEqual(p.parse_args(base+['--ul-bler-target-lower',str(v)]).ul_bler_target_lower,v)
   for bad in ('0','0.15','nan','inf','-0.11','0.1'):
    with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):p.parse_args(base+['--ul-bler-target-lower',bad])
  old=util.dry(ROOT/'run_link_trial.py',util.BASE);new=util.dry(HERE/'run_link_trial.py',util.BASE)
  self.assertEqual((old.returncode,new.returncode),(0,0),(old.stderr,new.stderr));base=json.loads(old.stdout);self.assertEqual(base,json.loads(new.stdout))
  for v in (.05,.11):
   got=util.dry(HERE/'run_link_trial.py',util.BASE+['--ul-bler-target-lower',str(v)])
   self.assertEqual(got.returncode,0,got.stderr);obj=json.loads(got.stdout);args=obj['arguments'];i=args.index('--ul-bler-target-lower')
   self.assertEqual(args[i+1],str(v));del args[i:i+2];self.assertEqual(obj,base)
  self.assertNotEqual(util.dry(HERE/'run_link_trial.py',['--ul-bler-target-lower','.11']).returncode,0)

 def test_profile_default_and_forward(self):
  old=load('original_profile',ROOT/'run_communication_profile.py');new=load('candidate_profile',HERE/'run_communication_profile.py')
  captures=[]
  for mod in (old,new):
   with patch.object(mod.subprocess,'run',side_effect=lambda args,**kw:captures.append(args) or argparse.Namespace(returncode=0)):
    self.assertEqual(mod.main(['fixture','--seconds','60','--gnb-ul-outcome-diag','--dry-run']),0)
  captures[1][1]=captures[0][1];self.assertEqual(captures[0],captures[1])
  for v in (.05,.11):
   with patch.object(new.subprocess,'run',side_effect=lambda args,**kw:captures.append(args) or argparse.Namespace(returncode=0)):
    self.assertEqual(new.main(['fixture','--seconds','60','--direction','ul','--gnb-ul-outcome-diag','--ul-bler-target-lower',str(v),'--dry-run']),0)
   args=captures[-1];self.assertEqual(args[args.index('--ul-bler-target-lower')+1],str(v))
  with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):new.main(['fixture','--ul-bler-target-lower','.11','--dry-run'])

 def test_config_only_four_explicit_keys(self):
  m=helper();old=config();self.assertEqual(m.configure_ul_bler_target_lower(old,None),old)
  for v in (.05,.11):
   new=m.configure_ul_bler_target_lower(old,v);self.assertEqual(m.ul_bler_config_values(new),effective(v))
   addition='\n  ul_bler_target_lower = '+str(v)+';\n  ul_bler_target_upper = 0.15;\n  ul_min_mcs = 0;\n  ul_harq_round_max = 4;'
   self.assertEqual(new.replace(addition,'',1),old)
   decorated='/* MACRLCs = ({ ul_bler_target_lower=0.9; }); */\n'+old+'\n# ul_bler_target_lower=0.9;\n'
   self.assertEqual(m.ul_bler_config_values(m.configure_ul_bler_target_lower(decorated,v)),effective(v))

 def test_config_ambiguities(self):
  m=helper();base='MACRLCs = ({num_cc=1; ul_max_mcs=28;});\n';good=m.configure_ul_bler_target_lower(base,.11)
  for bad in (base+base,base.replace('});','},{num_cc=1;});'),base.replace('num_cc=1','num_cc=2'),base.replace('num_cc=1','nested={}; num_cc=1'), 'outer={'+base+'};',base+'ul_bler_target_lower=.11;',good,base.replace('MACRLCs','MACs'),base+'disable_harq=1;',base.replace('ul_max_mcs=28','ul_max_mcs=27')):
   with self.subTest(bad=bad),self.assertRaises(AssertionError):m.configure_ul_bler_target_lower(bad,.11)
  for key,value in effective(.11).items():
   bad=good.replace(key+' = '+str(value)+';',key+' = 1;') if key!='ul_max_mcs' else good.replace('ul_max_mcs=28','ul_max_mcs=1')
   with self.subTest(key=key),self.assertRaises(AssertionError):m.ul_bler_config_values(bad)
  for value in (True,11,.1,'0.11'):
   with self.assertRaises(AssertionError):m.configure_ul_bler_target_lower(base,value)

 def test_live_config_identity_and_mutations(self):
  m=helper()
  with tempfile.TemporaryDirectory() as td:
   root=Path(td).resolve();m.ROOT=root;m.MAIN=root/'ran/build-dpdkrf/nr-softmodem';work=root/'private'/'fixture';work.mkdir(parents=True);cfg=work/'run.conf'
   source=root/'loader.c';source.write_text('source fixture');m.UL_BLER_SOURCE_FILES={str(source):m.sha(source)}
   for v in (.05,.11):
    cfg.write_text(m.configure_ul_bler_target_lower(config(),v));manifest={'role':'gnb','command':['taskset','-c','8-15',str(m.MAIN),'-O',str(cfg)],'files':{str(cfg):m.sha(cfg),str(m.MAIN):m.EXPECTED_MAIN_SHA256},'experiment_options':{'gnb_ul_outcome_diag':True}}
    m.bind_ul_bler_target_lower(manifest,cfg,v);prior={'state_verified':True,'executable_sha256':m.EXPECTED_MAIN_SHA256};argv=manifest['command'][3:]
    self.assertTrue(m.verify_ul_bler_config(root,work,manifest,argv,prior)['state_verified'])
    for case in ('hash','arg','duplicateO','override','value','prior','main','role','binding','undiag','case','parser'):
     mm=copy.deepcopy(manifest);pp=copy.deepcopy(prior);aa=argv[:]
     if case=='hash':mm['files'][str(cfg)]='wrong'
     elif case=='arg':aa[-1]='foreign.conf'
     elif case=='duplicateO':aa+=['-O',str(cfg)];mm['command'][3:]=aa
     elif case=='override':aa+=['--MACRLCs.[0].ul_bler_target_lower','.11'];mm['command'][3:]=aa
     elif case=='value':mm['experiment_options']['ul_bler_target_lower']=.05 if v==.11 else .11
     elif case=='prior':pp['state_verified']=False
     elif case=='main':mm['files'][str(m.MAIN)]='other'
     elif case=='role':mm['role']='ue'
     elif case=='binding':mm['ul_bler_target_diagnostic']['config_sha256']='other'
     elif case=='undiag':mm['experiment_options']['gnb_ul_outcome_diag']=False
     elif case=='case':mm['ul_bler_target_diagnostic']['case']='other'
     elif case=='parser':source.write_text('changed')
     with self.subTest(v=v,case=case),self.assertRaises(AssertionError):m.verify_ul_bler_config(root,work,mm,aa,pp)
     source.write_text('source fixture')
    cfg.write_text(cfg.read_text()+'\n# changed\n')
    with self.assertRaises(AssertionError):m.verify_ul_bler_config(root,work,manifest,argv,prior)
  self.assertIsNone(m.verify_ul_bler_config(None,None,{},[],{}))

 def test_role_and_recovery_binding(self):
  for name in ('radio_session.py','platform_control.py','run_link_trial.py'):
   tr=util.tree(HERE/name);guard=next(n for n in tr.body if isinstance(n,ast.If) and ast.unparse(n.test)=='a.ul_bler_target_lower is not None')
   a=argparse.Namespace(ul_bler_target_lower=.11,gnb_ul_outcome_diag=True,role='gnb');util.execute([guard],{'a':a});a.gnb_ul_outcome_diag=False
   with self.assertRaises(AssertionError):util.execute([guard],{'a':a})
   if name=='radio_session.py':
    a.gnb_ul_outcome_diag=True;a.role='ue'
    with self.assertRaises(AssertionError):util.execute([guard],{'a':a})
  tr=util.tree(HERE/'platform_control.py');forward=next(n for n in ast.walk(tr) if isinstance(n,ast.If) and ast.unparse(n.test)=="role == 'gnb' and a.ul_bler_target_lower is not None")
  for role in ('gnb','ue'):
   env={'role':role,'a':argparse.Namespace(ul_bler_target_lower=.11),'command':'start > log'};util.execute([forward],env);self.assertEqual('--ul-bler-target-lower 0.11' in env['command'],role=='gnb')
  tr=util.tree(HERE/'recovery_probe.py');guard=next(n for n in ast.walk(tr) if isinstance(n,ast.If) and ast.unparse(n.test)=="'--ul-bler-target-lower' in original_args")
  diag={'ul_bler_target_verification':{'state_verified':True,'requested':.11,'observed_config':{'case':'fixture-g1','effective_config':effective(.11)}}}
  for key in ('good','case','lower','upper','min','max','round','state'):
   d=copy.deepcopy(diag);o=d['ul_bler_target_verification'];c=o['observed_config']
   if key=='case':c['case']='wrong'
   elif key=='state':o['state_verified']=False
   elif key!='good':c['effective_config'][{'lower':'ul_bler_target_lower','upper':'ul_bler_target_upper','min':'ul_min_mcs','max':'ul_max_mcs','round':'ul_harq_round_max'}[key]]=9
   env={'original_args':['--ul-bler-target-lower','.11'],'diag':d,'current':'fixture-g1'}
   if key=='good':util.execute([guard],env)
   else:
    with self.assertRaises(AssertionError):util.execute([guard],env)

 def test_profile_requires_every_generation(self):
  m=load('profile_acceptance_fixture',HERE/'run_communication_profile.py');m.validate_continuity=lambda *a:{'required':False,'passed':True}
  a=argparse.Namespace(case='fixture',direction='ul',seconds=60,congestion='cubic',recovery_cycles=3,gnb_ul_outcome_diag=True,ul_bler_target_lower=.11)
  result={'full_window':True,'error':None,'protocol':'TCP','direction':'ul','name':'fixture-tcp','requested_seconds':60,'congestion':'cubic','streams':1,'receiver_mbps':1.8}
  out={'case':'fixture','cleanup':'owned_supervisors_exited','upf_buffer':'restored_original_getter','measurement':'completed','recovery':{'passed':True,'completed_cycles':3},'gnb_ul_outcome_final':{'passed':True,'cases':{}}}
  for case in ['fixture','fixture-g1','fixture-g2','fixture-g3']:
   out['gnb_ul_outcome_final']['cases'][case]={'verified':True,'case':case,'live':{'state_verified':True,'case':case,'ul_bler_target_verification':{'state_verified':True,'requested':.11,'observed_config':{'case':case,'effective_config':effective(.11)}}},'final':{'snapshot_present':True,'live_identity_verified':True,'case':case}}
  self.assertTrue(m.evaluate_acceptance(result,out,a,ROOT)['acceptance_passed'])
  for case in out['gnb_ul_outcome_final']['cases']:
   bad=copy.deepcopy(out);del bad['gnb_ul_outcome_final']['cases'][case]['live']['ul_bler_target_verification']
   self.assertFalse(m.evaluate_acceptance(result,bad,a,ROOT)['acceptance_passed'])
  a.ul_bler_target_lower=None
  for proof in out['gnb_ul_outcome_final']['cases'].values():del proof['live']['ul_bler_target_verification']
  report=m.evaluate_acceptance(result,out,a,ROOT);self.assertTrue(report['acceptance_passed']);self.assertNotIn('ul_bler_target_lower',report)

 def test_initial_platform_gate(self):
  tree=util.tree(HERE/'platform_control.py')
  guard=next(n for n in ast.walk(tree) if isinstance(n,ast.If) and ast.unparse(n.test)=='a.ul_bler_target_lower is not None' and 'configured' in ast.unparse(n))
  good={'ul_bler_target_verification':{'state_verified':True,'requested':.11,'observed_config':{'case':'fixture','effective_config':effective(.11)}}}
  for key in ('good','missing','case','value','upper','state'):
   observed=copy.deepcopy(good)
   if key=='missing':observed={}
   elif key=='case':observed['ul_bler_target_verification']['observed_config']['case']='wrong'
   elif key=='value':observed['ul_bler_target_verification']['requested']=.05
   elif key=='upper':observed['ul_bler_target_verification']['observed_config']['effective_config']['ul_bler_target_upper']=.2
   elif key=='state':observed['ul_bler_target_verification']['state_verified']=False
   env={'a':argparse.Namespace(name='fixture',ul_bler_target_lower=.11),'observed':observed}
   if key=='good':util.execute([guard],env)
   else:
    with self.assertRaises(AssertionError):util.execute([guard],env)

 def test_root_files_unchanged(self):
  manifest=json.loads((HERE/'file-manifest.json').read_text())
  for name,proof in manifest.items():self.assertEqual(hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),proof['baseline_sha256'])

if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (HERE/'test-results.json').write_text(json.dumps({'groups':r.testsRun,'passed':r.wasSuccessful(),'failures':len(r.failures),'errors':len(r.errors),'scope':'Local-only real-template/default-forwarding/config/argv/hash/role/recovery/all-generation acceptance checks; no RF or host connection'},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
