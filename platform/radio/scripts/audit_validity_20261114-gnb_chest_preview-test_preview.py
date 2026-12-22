import argparse, ast, contextlib, copy, hashlib, importlib.util, io, json, os
from pathlib import Path
import subprocess, sys, unittest

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
from rf_channel_plan import NAME,NAMES
BASE=['--software-fo','--fixed-rx-shift','1','--ue-sync-iq-gain2','--prach-linear-amp','128',
      '--rlc-poll-stage','rlc-poll-highest-v2-ul-outcome01','--gnb-ul-outcome-diag','--ul-lower-band-only']
def tree(path):return ast.parse(path.read_text(encoding='utf-8'))
def execute(nodes,env):exec(compile(ast.Module(nodes,type_ignores=[]),'fixture','exec'),env)
def parser(name):
    nodes=[];started=False
    for n in tree(HERE/name).body:
        if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='p' for x in n.targets):started=True
        if started:
            if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='a' for x in n.targets):break
            nodes.append(n)
    env={'argparse':argparse,'NAME':NAME,'NAMES':NAMES,'__doc__':'fixture'};execute(nodes,env);return env['p']
def dry(path,args):
    return subprocess.run([sys.executable,str(path),'chest_fixture',*args,'--dry-run'],capture_output=True,text=True,cwd=ROOT,env={**os.environ,'PYTHONPATH':str(ROOT)})
def gate():
    spec=importlib.util.spec_from_file_location('gnb_chest_gate',HERE/'gnb_ul_outcome_diag.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

class Tests(unittest.TestCase):
    def test_parser_and_bounds(self):
        for n,b in [('radio_session.py',['gnb','fixture']),('platform_control.py',['start','fixture']),('run_link_trial.py',['fixture'])]:
            p=parser(n);self.assertIsNone(p.parse_args(b).gnb_chest_freq)
            for v in (0,1):self.assertEqual(p.parse_args(b+['--gnb-chest-freq',str(v)]).gnb_chest_freq,v)
            for v in ('-1','2','nan','0.5'):
                with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):p.parse_args(b+['--gnb-chest-freq',v])

    def test_default_and_forwarding(self):
        old=dry(ROOT/'run_link_trial.py',BASE);new=dry(HERE/'run_link_trial.py',BASE)
        self.assertEqual((old.returncode,new.returncode),(0,0),(old.stderr,new.stderr));base=json.loads(old.stdout)
        self.assertEqual(base,json.loads(new.stdout))
        for v in (0,1):
            r=dry(HERE/'run_link_trial.py',BASE+['--gnb-chest-freq',str(v)])
            self.assertEqual(r.returncode,0,r.stderr);result=json.loads(r.stdout)
            args=result['arguments'];i=args.index('--gnb-chest-freq');self.assertEqual(args[i+1],str(v));del args[i:i+2]
            self.assertEqual(result,base)
        for args in [[],['--gnb-reference'],['--reference-reliable-v2']]:
            r=dry(HERE/'run_link_trial.py',args+['--gnb-chest-freq','1']);self.assertNotEqual(r.returncode,0)

    def test_manifest_blocks_unchanged(self):
        old=tree(ROOT/'radio_session.py');new=tree(HERE/'radio_session.py')
        def blocks(t):return [n for n in t.body if isinstance(n,ast.If) and any(isinstance(x,ast.Assign) and any(isinstance(y,ast.Subscript) and 'manifest' in ast.unparse(y) for y in x.targets) for x in n.body)]
        ob=blocks(old);nb=blocks(new)
        added=[n for n in nb if ast.unparse(n.test)=='a.gnb_chest_freq is not None']
        self.assertEqual(len(added),1)
        self.assertEqual([ast.dump(n) for n in ob],[ast.dump(n) for n in nb if n not in added])
        for v in (None,0,1):
            env={'a':argparse.Namespace(gnb_chest_freq=v),'manifest':{'experiment_options':{},'files':{'ldpc':'unchanged'}}}
            execute(added,env);self.assertEqual(env['manifest']['files'],{'ldpc':'unchanged'})
            self.assertEqual(env['manifest']['experiment_options'],{} if v is None else {'gnb_chest_freq':v})

    def test_role_and_native_command(self):
        for name in ('radio_session.py','platform_control.py','run_link_trial.py'):
            nodes=[n for n in tree(HERE/name).body if isinstance(n,ast.If) and ast.unparse(n.test)=='a.gnb_chest_freq is not None']
            guard=nodes[0]
            a=argparse.Namespace(gnb_chest_freq=1,gnb_ul_outcome_diag=True,role='gnb')
            execute([guard],{'a':a});a.gnb_ul_outcome_diag=False
            with self.assertRaises(AssertionError):execute([guard],{'a':a})
            if name=='radio_session.py':
                a.gnb_ul_outcome_diag=True;a.role='ue'
                with self.assertRaises(AssertionError):execute([guard],{'a':a})
        forward=next(n for n in ast.walk(tree(HERE/'platform_control.py')) if isinstance(n,ast.If) and 'a.gnb_chest_freq is not None' in ast.unparse(n.test) and "role == 'gnb'" in ast.unparse(n.test))
        native=next(n for n in tree(HERE/'radio_session.py').body if isinstance(n,ast.If) and "a.role == 'gnb' and a.gnb_chest_freq is not None"==ast.unparse(n.test))
        for role in ('gnb','ue'):
            a=argparse.Namespace(role=role,gnb_chest_freq=1);e={'role':role,'a':a,'command':'start > log'};execute([forward],e)
            self.assertEqual('--gnb-chest-freq 1' in e['command'],role=='gnb')
            e={'a':a,'args':['binary']};execute([native],e);self.assertEqual(e['args'],['binary','--chest-freq','1'] if role=='gnb' else ['binary'])

    def test_actual_argv_gate_negatives(self):
        m=gate();exe=str(m.MAIN)
        self.assertIsNone(m.verify_chest_argument({},[],{}))
        for v in (0,1):
            manifest={'role':'gnb','command':['taskset','-c','2',exe,'--chest-freq',str(v)],'experiment_options':{'gnb_chest_freq':v,'gnb_ul_outcome_diag':True}}
            proof={'state_verified':True,'executable_sha256':m.EXPECTED_MAIN_SHA256};argv=manifest['command'][3:]
            self.assertTrue(m.verify_chest_argument(manifest,argv,proof)['state_verified'])
            for case in ('mismatch','duplicate','equals','missing','foreign','badproof','badsha','bool','choice','role','undiag'):
                mm=copy.deepcopy(manifest);pp=copy.deepcopy(proof);aa=argv[:]
                if case=='mismatch':aa[-1]=str(1-v)
                elif case=='duplicate':aa+=['--chest-freq',str(v)];mm['command'][3:]=aa
                elif case=='equals':aa=[exe,'--chest-freq='+str(v)];mm['command'][3:]=aa
                elif case=='missing':aa=[exe];mm['command'][3:]=aa
                elif case=='foreign':aa[0]='/reference/nr-softmodem';mm['command'][3:]=aa
                elif case=='badproof':pp['state_verified']=False
                elif case=='badsha':pp['executable_sha256']='wrong'
                elif case=='bool':mm['experiment_options']['gnb_chest_freq']=True
                elif case=='choice':mm['experiment_options']['gnb_chest_freq']=2
                elif case=='role':mm['role']='ue'
                elif case=='undiag':mm['experiment_options']['gnb_ul_outcome_diag']=False
                with self.subTest(v=v,case=case),self.assertRaises(AssertionError):m.verify_chest_argument(mm,aa,pp)

if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Tests);result=unittest.TextTestRunner(verbosity=2).run(suite)
    (HERE/'test-results.json').write_text(json.dumps({'tests':result.testsRun,'passed':result.wasSuccessful(),'failures':len(result.failures),'errors':len(result.errors),'scope':'Local parser/AST/default dry-run/native argv fixtures; inherited strict process gate is reused, not mocked as a live RF measurement'},indent=2)+'\n',encoding='utf-8')
    raise SystemExit(not result.wasSuccessful())
