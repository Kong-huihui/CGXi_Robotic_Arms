import argparse, ast, contextlib, copy, hashlib, io, json, os, re
from pathlib import Path
import subprocess, sys, tempfile, unittest

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
from rf_channel_plan import NAME,NAMES

def tree(name,root=HERE):return ast.parse((root/name).read_text(encoding='utf8'))
def execute(nodes,env):exec(compile(ast.Module(nodes,type_ignores=[]),'fixture','exec'),env)
def parser(name):
    nodes=[];start=False
    for n in tree(name).body:
        if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='p' for x in n.targets):start=True
        if start:
            if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='a' for x in n.targets):break
            nodes.append(n)
    env={'argparse':argparse,'NAME':NAME,'NAMES':NAMES,'__doc__':'fixture'};execute(nodes,env)
    return env['p']
def dry(path,extra):
    return subprocess.run([sys.executable,str(path),'ul_bler_fixture','--software-fo','--fixed-rx-shift','1','--ue-sync-iq-gain2','--prach-linear-amp','128',*extra,'--dry-run'],cwd=ROOT,env={**os.environ,'PYTHONPATH':str(ROOT)},capture_output=True,text=True)
def functions():
    env={'re':re,'hashlib':hashlib}
    execute([n for n in tree('radio_session.py').body if isinstance(n,ast.FunctionDef) and n.name in ('configure_ul_bler_diagnostic','bind_ul_bler_diagnostic')],env)
    return env['configure_ul_bler_diagnostic'],env['bind_ul_bler_diagnostic']

class Tests(unittest.TestCase):
    def test_parser_only_explicit_finite_choice(self):
        for name,base in [('radio_session.py',['gnb','fixture']),('platform_control.py',['start','fixture']),('run_link_trial.py',['fixture'])]:
            p=parser(name);self.assertIsNone(p.parse_args(base).ul_bler_lower)
            self.assertEqual(p.parse_args(base+['--ul-bler-lower','0.11']).ul_bler_lower,0.11)
            for bad in ('nan','inf','-inf','0.05','0.15','1','abc'):
                with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):p.parse_args(base+['--ul-bler-lower',bad])
    def test_default_dryrun_identical_and_single_forward(self):
        old=dry(ROOT/'run_link_trial.py',[]);new=dry(HERE/'run_link_trial.py',[])
        self.assertEqual((old.returncode,new.returncode),(0,0));self.assertEqual(json.loads(old.stdout),json.loads(new.stdout))
        yes=dry(HERE/'run_link_trial.py',['--ul-bler-lower','0.11']);self.assertEqual(yes.returncode,0,yes.stderr)
        args=json.loads(yes.stdout)['arguments'];self.assertEqual(args.count('--ul-bler-lower'),1)
        i=args.index('--ul-bler-lower');self.assertEqual(args.pop(i+1),'0.11');args.pop(i)
        self.assertEqual(args,json.loads(old.stdout)['arguments'])
    def test_only_gnb_and_owned_guards(self):
        for name in ('radio_session.py','platform_control.py'):
            guard=next(n for n in tree(name).body if isinstance(n,ast.If) and ast.unparse(n.test)=='a.ul_bler_lower is not None')
            a=argparse.Namespace(ul_bler_lower=.11,role='gnb',gnb_reference=False,ue_reference=False,reference_current_io=False)
            execute([guard],{'a':a})
            for key,value in [('gnb_reference',True),('ue_reference',True),('reference_current_io',True)]+([('role','ue')] if name=='radio_session.py' else []):
                b=copy.copy(a);setattr(b,key,value)
                with self.assertRaises(AssertionError):execute([guard],{'a':b})
        forward=next(n for n in ast.walk(tree('platform_control.py')) if isinstance(n,ast.If) and ast.unparse(n.test)=="role == 'gnb' and a.ul_bler_lower is not None")
        for role in ('gnb','ue'):
            env={'role':role,'a':argparse.Namespace(ul_bler_lower=.11),'command':'start > log'};execute([forward],env)
            self.assertEqual('--ul-bler-lower 0.11' in env['command'],role=='gnb')
    def test_exact_config_delta_and_duplicate_rejection(self):
        configure,_=functions()
        base='MACRLCs = ({\n  ul_max_mcs = 28;\n  ul_harq_round_max = 4;\n});\nsecurity = unchanged;\n'
        self.assertEqual(configure(base,None),base)
        new=configure(base,.11)
        self.assertEqual(new.replace('  ul_bler_target_lower = 0.11;\n  ul_bler_target_upper = 0.15;\n',''),base)
        for bad in [new,base.replace('28','27'),base.replace('  ul_max_mcs','  ul_min_mcs = 2;\n  ul_max_mcs'),base+base]:
            with self.assertRaises(AssertionError):configure(bad,.11)
        for bad in (True,.05,float('nan'),float('inf')):
            with self.assertRaises(AssertionError):configure(base,bad)
    def test_manifest_bound_config_and_argv(self):
        configure,bind=functions()
        with tempfile.TemporaryDirectory() as directory:
            config=Path(directory)/'run.conf';config.write_text(configure('  ul_max_mcs = 28;\n',.11))
            def manifest():return {'role':'gnb','command':['taskset','-c','8-15','/registered/nr-softmodem','-O',str(config)],'files':{str(config):hashlib.sha256(config.read_bytes()).hexdigest()},'experiment_options':{}}
            m=manifest();old=copy.deepcopy(m);bind(m,config,None);self.assertEqual(m,old)
            bind(m,config,.11);self.assertEqual(m['ul_bler_diagnostic']['lower'],.11);self.assertEqual(m['ul_bler_diagnostic']['upper'],.15)
            for case in ('hash','argv','role','duplicateO','config'):
                m=manifest();raw=config.read_bytes()
                if case=='hash':m['files'][str(config)]='bad'
                elif case=='argv':m['command'][-1]+='other'
                elif case=='role':m['role']='ue'
                elif case=='duplicateO':m['command']+=['-O',str(config)]
                elif case=='config':config.write_bytes(raw.replace(b'0.15',b'0.16'));m['files'][str(config)]=hashlib.sha256(config.read_bytes()).hexdigest()
                with self.subTest(case=case),self.assertRaises(AssertionError):bind(m,config,.11)
                config.write_bytes(raw)
    def test_unrelated_manifest_blocks_unchanged(self):
        # Catch accidental re-parenting such as the prior chest/LDPC preview defect.
        for name in ('radio_session.py','platform_control.py','run_link_trial.py'):
            old=tree(name,ROOT);new=tree(name)
            def without_added(t):
                body=[]
                for n in t.body:
                    rendered=ast.unparse(n)
                    if isinstance(n,ast.FunctionDef) and n.name in ('configure_ul_bler_diagnostic','bind_ul_bler_diagnostic'):continue
                    if isinstance(n,(ast.If,ast.Expr)) and ('ul_bler_lower' in rendered or 'bind_ul_bler_diagnostic' in rendered):
                        # Nested existing gNB config tree retains its original nodes except the one added child.
                        if isinstance(n,ast.If) and ast.unparse(n.test)=="a.role == 'gnb'":
                            n=copy.deepcopy(n);n.body=[x for x in n.body if 'ul_bler_lower' not in ast.unparse(x)]
                        elif rendered.startswith("p.add_argument('--ul-bler-lower'") or 'ul_bler_lower' in ast.unparse(n.test if isinstance(n,ast.If) else n):continue
                    body.append(n)
                return ast.dump(ast.Module(body,type_ignores=[]))
            # Dedicated LDPC block must stay byte-for-byte AST equal, even with config helper additions.
            if name=='radio_session.py':
                pick=lambda t:[ast.dump(n) for n in t.body if isinstance(n,ast.If) and ast.unparse(n.test)=='a.ue_ldpc_input_shift is not None']
                self.assertEqual(pick(old),pick(new))

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (HERE/'test-results.json').write_text(json.dumps({'groups':result.testsRun,'passed':result.wasSuccessful(),'failures':len(result.failures),'errors':len(result.errors),'scope':'Parser, default dry-run, role forwarding, config exact delta, actual AST binding/negative fixtures; no RF or SSH'},indent=2)+'\n')
    raise SystemExit(0 if result.wasSuccessful() else 1)
