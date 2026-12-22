import argparse,ast,contextlib,copy,hashlib,importlib.util,io,json,os,sys,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];sys.path.insert(0,str(ROOT))

def load(name,path):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
util=load('chest_test_util',HERE.parent/'gnb_chest_preview/test_preview.py');util.HERE=HERE
def helper():return load('ldpc_fixture_helper',HERE/'gnb_ul_outcome_diag.py')
def actual_config():return (ROOT/'private_snapshots/rf_channel_plan/gnb-273-nea2.conf').read_text(encoding='utf8')

class Tests(unittest.TestCase):
 def test_parser_default_and_forwarding(self):
  for n,b in [('radio_session.py',['gnb','fixture']),('platform_control.py',['start','fixture']),('run_link_trial.py',['fixture'])]:
   p=util.parser(n);self.assertIsNone(p.parse_args(b).gnb_ldpc_iterations)
   for v in (8,16):self.assertEqual(p.parse_args(b+['--gnb-ldpc-iterations',str(v)]).gnb_ldpc_iterations,v)
   for v in ('0','12','17','nan','8.0'):
    with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):p.parse_args(b+['--gnb-ldpc-iterations',v])
  old=util.dry(ROOT/'run_link_trial.py',util.BASE);new=util.dry(HERE/'run_link_trial.py',util.BASE)
  self.assertEqual((old.returncode,new.returncode),(0,0));expected=json.loads(old.stdout);self.assertEqual(expected,json.loads(new.stdout))
  for v in (8,16):
   got=util.dry(HERE/'run_link_trial.py',util.BASE+['--gnb-ldpc-iterations',str(v)])
   self.assertEqual(got.returncode,0,got.stderr);obj=json.loads(got.stdout);args=obj['arguments'];i=args.index('--gnb-ldpc-iterations')
   self.assertEqual(args[i+1],str(v));del args[i:i+2];self.assertEqual(obj,expected)
  bad=util.dry(HERE/'run_link_trial.py',['--gnb-ldpc-iterations','16']);self.assertNotEqual(bad.returncode,0)

 def test_actual_config_one_line_only(self):
  m=helper();old=actual_config();self.assertEqual(m.configure_gnb_ldpc_iterations(old,None),old)
  for v in (8,16):
   new=m.configure_gnb_ldpc_iterations(old,v)
   self.assertEqual(m.gnb_ldpc_config_value(new),v)
   self.assertEqual(new.replace('\n  max_ldpc_iterations = '+str(v)+';', '',1),old)
   # Real text plus harmless comments containing keywords/braces remains valid.
   decorated='/* L1s = ({ max_ldpc_iterations = 99; }); */\n'+old+'\n# max_ldpc_iterations = 99;\n'
   self.assertEqual(m.gnb_ldpc_config_value(m.configure_gnb_ldpc_iterations(decorated,v)),v)

 def test_ambiguous_config_rejected(self):
  m=helper();base='L1s = (\n{\n num_cc = 1;\n});\n'
  good=m.configure_gnb_ldpc_iterations(base,16)
  for bad in (base+base,base.replace('});','},{num_cc=1;});'),base.replace('num_cc = 1;','num_cc=2;'),base.replace('num_cc = 1;','num_cc=1; child={};'), 'outer={'+base+'};',base+'max_ldpc_iterations=8;',good,base.replace('L1s','L2s')):
   with self.subTest(bad=bad),self.assertRaises(AssertionError):m.configure_gnb_ldpc_iterations(bad,16)
  for bad in (good.replace('= 16;','= 12;'),good+'max_ldpc_iterations=16;',good.replace('max_ldpc_iterations = 16;',''),good.replace('max_ldpc_iterations = 16;','max_ldpc_iterations=16; max_ldpc_iterations=16;')):
   with self.assertRaises(AssertionError):m.gnb_ldpc_config_value(bad)
  for v in (True,12,16.0,'16'):
   with self.assertRaises(AssertionError):m.configure_gnb_ldpc_iterations(base,v)

 def test_binding_and_live_config_negatives(self):
  m=helper()
  with tempfile.TemporaryDirectory() as td:
   root=Path(td).resolve();m.ROOT=root;m.MAIN=root/'ran/build-dpdkrf/nr-softmodem'
   work=root/'private'/'fixture';work.mkdir(parents=True);config=work/'run.conf'
   for v in (8,16):
    text=m.configure_gnb_ldpc_iterations(actual_config(),v);config.write_text(text,encoding='utf8')
    manifest={'role':'gnb','command':['taskset','-c','8-15',str(m.MAIN),'-O',str(config)],'files':{str(config):m.sha(config),str(m.MAIN):m.EXPECTED_MAIN_SHA256},'experiment_options':{'gnb_ul_outcome_diag':True}}
    m.bind_gnb_ldpc_iterations(manifest,config,v);prior={'state_verified':True,'executable_sha256':m.EXPECTED_MAIN_SHA256}
    argv=manifest['command'][3:];self.assertTrue(m.verify_ldpc_config(root,work,manifest,argv,prior)['state_verified'])
    for case in ('hash','arg','duplicateO','override','budget','prior','main','role','binding','undiag'):
     mm=copy.deepcopy(manifest);pp=copy.deepcopy(prior);aa=argv[:]
     if case=='hash':mm['files'][str(config)]='wrong'
     elif case=='arg':aa[-1]='foreign.conf'
     elif case=='duplicateO':aa+=['-O',str(config)];mm['command'][3:]=aa
     elif case=='override':aa+=['--L1s.[0].max_ldpc_iterations','1'];mm['command'][3:]=aa
     elif case=='budget':mm['experiment_options']['gnb_ldpc_iterations']=16 if v==8 else 8
     elif case=='prior':pp['state_verified']=False
     elif case=='main':mm['files'][str(m.MAIN)]='other'
     elif case=='role':mm['role']='ue'
     elif case=='binding':mm['gnb_ldpc_iteration_diagnostic']['config_sha256']='other'
     elif case=='undiag':mm['experiment_options']['gnb_ul_outcome_diag']=False
     with self.subTest(v=v,case=case),self.assertRaises(AssertionError):m.verify_ldpc_config(root,work,mm,aa,pp)
    config.write_text(text+'\n# post-launch mutation\n',encoding='utf8')
    with self.assertRaises(AssertionError):m.verify_ldpc_config(root,work,manifest,argv,prior)
  self.assertIsNone(m.verify_ldpc_config(None,None,{},[],{}))

 def test_existing_manifest_and_role_paths(self):
  def relevant(p):
   return [n for n in ast.parse(p.read_text(encoding='utf8')).body if isinstance(n,ast.If) and 'manifest' in ast.unparse(n)]
  old=relevant(ROOT/'radio_session.py');new=relevant(HERE/'radio_session.py')
  addition=[n for n in new if ast.unparse(n.test)=='a.gnb_ldpc_iterations is not None']
  self.assertEqual(len(addition),1);self.assertEqual([ast.dump(x) for x in old],[ast.dump(x) for x in new if x not in addition])
  for name in ('radio_session.py','platform_control.py','run_link_trial.py'):
   tr=ast.parse((HERE/name).read_text(encoding='utf8'));guard=next(n for n in tr.body if isinstance(n,ast.If) and ast.unparse(n.test)=='a.gnb_ldpc_iterations is not None')
   a=argparse.Namespace(gnb_ldpc_iterations=16,gnb_ul_outcome_diag=True,role='gnb');util.execute([guard],{'a':a})
   a.gnb_ul_outcome_diag=False
   with self.assertRaises(AssertionError):util.execute([guard],{'a':a})
   if name=='radio_session.py':
    a.gnb_ul_outcome_diag=True;a.role='ue'
    with self.assertRaises(AssertionError):util.execute([guard],{'a':a})
  tr=ast.parse((HERE/'platform_control.py').read_text(encoding='utf8'));forward=next(n for n in ast.walk(tr) if isinstance(n,ast.If) and "role == 'gnb' and a.gnb_ldpc_iterations is not None"==ast.unparse(n.test))
  for role in ('gnb','ue'):
   e={'role':role,'a':argparse.Namespace(gnb_ldpc_iterations=16),'command':'start > log'};util.execute([forward],e);self.assertEqual('--gnb-ldpc-iterations 16' in e['command'],role=='gnb')

if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (HERE/'test-results.json').write_text(json.dumps({'groups':r.testsRun,'passed':r.wasSuccessful(),'failures':len(r.failures),'errors':len(r.errors),'scope':'Local actual-config one-line delta, ambiguity rejection, prior-identity/config/argv binding negatives, role/default dry-run and AST regression'},indent=2)+'\n',encoding='utf8')
 raise SystemExit(not r.wasSuccessful())
