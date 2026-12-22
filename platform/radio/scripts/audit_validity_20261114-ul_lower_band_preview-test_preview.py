import argparse, ast, contextlib, copy, hashlib, io, json, os, re
from pathlib import Path
import subprocess, sys, tempfile, unittest
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];sys.path.insert(0,str(ROOT))
from rf_channel_plan import NAME,NAMES,values,configure_gnb

def tree(name,root=HERE):return ast.parse((root/name).read_text(encoding='utf8'))
def execute(nodes,env):exec(compile(ast.Module(nodes,type_ignores=[]),'fixture','exec'),env)
def funcs():
    env={'re':re,'hashlib':hashlib}
    execute([n for n in tree('radio_session.py').body if isinstance(n,ast.FunctionDef) and ('ul_lower_band' in n.name)],env)
    return env['configure_ul_lower_band_only'],env['bind_ul_lower_band_only']
def parser(name):
    nodes=[];start=False
    for n in tree(name).body:
        if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='p' for x in n.targets):start=True
        if start:
            if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='a' for x in n.targets):break
            nodes.append(n)
    env={'argparse':argparse,'NAME':NAME,'NAMES':NAMES,'__doc__':'fixture'};execute(nodes,env);return env['p']
def dry(path,extra):
    return subprocess.run([sys.executable,str(path),'ul_band_fixture','--software-fo','--fixed-rx-shift','1','--ue-sync-iq-gain2','--prach-linear-amp','128',*extra,'--dry-run'],cwd=ROOT,env={**os.environ,'PYTHONPATH':str(ROOT)},capture_output=True,text=True)
def base_config(name=NAME):return configure_gnb((ROOT/'private_snapshots/rf_channel_plan/gnb-273-nea2.conf').read_text(encoding='utf8'),name)

class Tests(unittest.TestCase):
    def test_cli_default_and_gnb_only(self):
        for name,base in [('radio_session.py',['gnb','fixture']),('platform_control.py',['start','fixture']),('run_link_trial.py',['fixture'])]:
            p=parser(name);self.assertFalse(p.parse_args(base).ul_lower_band_only)
            self.assertTrue(p.parse_args(base+['--ul-lower-band-only']).ul_lower_band_only)
            with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):p.parse_args(base+['--ul-lower-band-only','1'])
        for name in ('radio_session.py','platform_control.py'):
            guard=next(n for n in tree(name).body if isinstance(n,ast.If) and ast.unparse(n.test)=='a.ul_lower_band_only')
            a=argparse.Namespace(ul_lower_band_only=True,gnb_reference=False,ue_reference=False,reference_current_io=False,rf_plan=NAME,role='gnb')
            execute([guard],{'a':a,'values':values})
            for key,val in [('gnb_reference',True),('ue_reference',True),('reference_current_io',True),('rf_plan',NAMES[1])]+([('role','ue')] if name=='radio_session.py' else []):
                b=copy.copy(a);setattr(b,key,val)
                with self.assertRaises(AssertionError):execute([guard],{'a':b,'values':values})
        forward=next(n for n in ast.walk(tree('platform_control.py')) if isinstance(n,ast.If) and ast.unparse(n.test)=="role == 'gnb' and a.ul_lower_band_only")
        for role in ('ue','gnb'):
            env={'a':argparse.Namespace(ul_lower_band_only=True),'role':role,'command':'start > log'};execute([forward],env)
            self.assertEqual('--ul-lower-band-only' in env['command'],role=='gnb')
    def test_default_dryrun_and_option_only_delta(self):
        old=dry(ROOT/'run_link_trial.py',[]);new=dry(HERE/'run_link_trial.py',[])
        self.assertEqual((old.returncode,new.returncode),(0,0));self.assertEqual(json.loads(old.stdout),json.loads(new.stdout))
        yes=dry(HERE/'run_link_trial.py',['--ul-lower-band-only']);self.assertEqual(yes.returncode,0,yes.stderr)
        args=json.loads(yes.stdout)['arguments'];self.assertEqual(args.count('--ul-lower-band-only'),1);args.remove('--ul-lower-band-only')
        self.assertEqual(args,json.loads(old.stdout)['arguments'])
        bad=dry(HERE/'run_link_trial.py',['--ul-lower-band-only','--rf-plan',NAMES[1]]);self.assertNotEqual(bad.returncode,0)
    def test_actual_private_config_exact_one_field_delta(self):
        change,_=funcs()
        for plan in (NAME,NAMES[2]):
            old=base_config(plan);self.assertEqual(change(old,False,plan),old)
            new=change(old,True,plan);mask=','.join(str(x) for x in range(135,273))
            self.assertEqual(new.replace('"'+mask+'"','"135,136,137,138"',1),old)
            for bad in (new,old.replace('"135,136,137,138"','"135,136,138"'),old+'\n ul_prbblacklist = "135,136,137,138"\n'):
                with self.assertRaises(AssertionError):change(bad,True,plan)
            for key in ('prach_ConfigurationIndex','prach_msg1_FDM','prach_msg1_FrequencyStart','msg1_SubcarrierSpacing'):
                bad=re.sub(r'(\b'+key+r'\s*=\s*)[0-9]+',r'\g<1>99',old)
                with self.assertRaises(AssertionError):change(bad,True,plan)
        with self.assertRaises(AssertionError):change(base_config(NAMES[1]),True,NAMES[1])
    def test_manifest_bytes_and_role_path_binding(self):
        change,bind=funcs()
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'run.conf';p.write_text(change(base_config(),True,NAME),encoding='utf8')
            def make():return {'role':'gnb','command':['taskset','-c','8-15','/registered/nr-softmodem','-O',str(p)],'files':{str(p):hashlib.sha256(p.read_bytes()).hexdigest()},'experiment_options':{},'rf_channel_plan':values(NAME)}
            m=make();old=copy.deepcopy(m);bind(m,p,False,NAME);self.assertEqual(m,old)
            bind(m,p,True,NAME);self.assertEqual(m['ul_lower_band_diagnostic']['blacklisted_prb_count'],138)
            for case in ('hash','path','role','plan','duplicatedO','mask'):
                m=make();original=p.read_bytes()
                if case=='hash':m['files'][str(p)]='bad'
                elif case=='path':m['command'][-1]+='other'
                elif case=='role':m['role']='ue'
                elif case=='plan':m['rf_channel_plan']['prbs']=217
                elif case=='duplicatedO':m['command']+=['-O',str(p)]
                else:p.write_bytes(original.replace(b'135,136,137,138,139',b'135,136,137,138,140'));m['files'][str(p)]=hashlib.sha256(p.read_bytes()).hexdigest()
                with self.subTest(case=case),self.assertRaises(AssertionError):bind(m,p,True,NAME)
                p.write_bytes(original)
    def test_entire_unrelated_ast_unchanged(self):
        class Strip(ast.NodeTransformer):
            def visit_FunctionDef(self,n):return None if 'ul_lower_band' in n.name else self.generic_visit(n)
            def visit_If(self,n):return None if 'ul_lower_band_only' in ast.unparse(n.test) else self.generic_visit(n)
            def visit_Expr(self,n):return None if ('--ul-lower-band-only' in ast.unparse(n) or 'bind_ul_lower_band_only' in ast.unparse(n)) else self.generic_visit(n)
            def visit_ImportFrom(self,n):
                if n.module=='rf_channel_plan':n.names=[x for x in n.names if x.name!='values']
                return n
        for name in ('radio_session.py','platform_control.py','run_link_trial.py'):
            self.assertEqual(ast.dump(Strip().visit(tree(name,ROOT))),ast.dump(Strip().visit(tree(name))))
    def test_longest_interval_prediction(self):
        def largest(blocked):
            ranges=[];start=None
            for rb in range(274):
                if rb<273 and rb not in blocked:
                    if start is None:start=rb
                elif start is not None:ranges.append((start,rb-start));start=None
            return max(ranges,key=lambda p:p[1])
        self.assertEqual(largest(set(range(135,139))),(0,135))
        self.assertEqual(largest(set(range(135,139))|set(range(12))),(139,134))
        self.assertEqual(largest(set(range(135,273))),(0,135))
        self.assertEqual(largest(set(range(135,273))|set(range(12))),(12,123))

if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (HERE/'test-results.json').write_text(json.dumps({'groups':r.testsRun,'passed':r.wasSuccessful(),'failures':len(r.failures),'errors':len(r.errors),'scope':'Local AST/parser/dryrun/actual-config hash fixtures and longest-interval model; no RF/SSH. Actual RRC or allocations are not measured by fixtures.'},indent=2)+'\n')
    raise SystemExit(0 if r.wasSuccessful() else 1)
