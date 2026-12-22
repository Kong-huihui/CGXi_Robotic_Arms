import argparse, ast, contextlib, copy, hashlib, io, json, os
from pathlib import Path
import subprocess, sys, unittest, tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
from rf_channel_plan import NAME,NAMES

def parser(name):
    tree=ast.parse((HERE/name).read_text(encoding='utf-8'))
    nodes=[];started=False
    for node in tree.body:
        if isinstance(node,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='p' for x in node.targets):started=True
        if started:
            if isinstance(node,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='a' for x in node.targets):break
            nodes.append(node)
    env={'argparse':argparse,'NAME':NAME,'NAMES':NAMES,'__doc__':'fixture'}
    exec(compile(ast.Module(nodes,type_ignores=[]),name,'exec'),env)
    return env['p']

def pure_gate():
    tree=ast.parse((HERE/'verify_ue_control.py').read_text())
    n=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='verify_chest_frequency')
    env={};exec(compile(ast.Module([n],type_ignores=[]),'gate','exec'),env)
    return env['verify_chest_frequency']

def dry(path,args):
    env=dict(os.environ);env['PYTHONPATH']=str(ROOT)
    return subprocess.run([sys.executable,str(path),'chest_fixture',*args,'--dry-run'],capture_output=True,text=True,env=env,cwd=ROOT)

BASE=['--software-fo','--fixed-rx-shift','1','--ue-sync-iq-gain2','--prach-linear-amp','128']

class Tests(unittest.TestCase):
    def test_actual_manifest_construction_and_ldpc_body(self):
        def manifest_nodes(path):
            tree=ast.parse(path.read_text(encoding='utf-8'))
            result=[]
            for node in tree.body:
                if not isinstance(node,ast.If):continue
                if ast.unparse(node.test) not in ('a.ue_ldpc_input_shift is not None','a.ue_chest_freq is not None'):continue
                if any(isinstance(x,ast.Assign) and any(isinstance(y,ast.Subscript) and 'manifest' in ast.unparse(y) for y in x.targets) for x in node.body):result.append(node)
            return result
        original=manifest_nodes(ROOT/'radio_session.py');preview=manifest_nodes(HERE/'radio_session.py')
        self.assertEqual(len(original),1);self.assertEqual(len(preview),2)
        old_ldpc=original[0];new_ldpc=next(n for n in preview if ast.unparse(n.test)=='a.ue_ldpc_input_shift is not None')
        self.assertEqual(ast.dump(old_ldpc),ast.dump(new_ldpc))
        with tempfile.TemporaryDirectory() as d:
            build=Path(d);(build/'libldpc.so').write_bytes(b'fixture actual library bytes')
            for shift in (None,0,1):
                for chest in (None,0,1):
                    a=argparse.Namespace(ue_ldpc_input_shift=shift,ue_chest_freq=chest)
                    def execute(nodes):
                        env={'a':a,'build':build,'hashlib':hashlib,'manifest':{'experiment_options':{},'files':{}}}
                        exec(compile(ast.Module(nodes,type_ignores=[]),'manifest','exec'),env)
                        return env['manifest']
                    old=execute(original);new=execute(preview)
                    if chest is not None:self.assertEqual(new['experiment_options'].pop('ue_chest_freq'),chest)
                    self.assertEqual(new,old)
                    self.assertEqual(bool(new['files']),shift is not None)

    def test_parser_bounds(self):
        for name,base in [('radio_session.py',['ue','fixture']),('platform_control.py',['start','fixture']),('run_link_trial.py',['fixture'])]:
            p=parser(name)
            self.assertIsNone(p.parse_args(base).ue_chest_freq)
            for v in ('0','1'):self.assertEqual(p.parse_args(base+['--ue-chest-freq',v]).ue_chest_freq,int(v))
            for v in ('-1','2','abc'):
                with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):p.parse_args(base+['--ue-chest-freq',v])

    def test_default_identical(self):
        old=dry(ROOT/'run_link_trial.py',BASE);new=dry(HERE/'run_link_trial.py',BASE)
        self.assertEqual((old.returncode,new.returncode),(0,0))
        self.assertEqual(json.loads(old.stdout),json.loads(new.stdout))

    def test_ue_only_forward_and_manifest(self):
        for value in (0,1):
            got=dry(HERE/'run_link_trial.py',BASE+['--ue-chest-freq',str(value)])
            self.assertEqual(got.returncode,0,got.stderr)
            args=json.loads(got.stdout)['arguments'];self.assertEqual(args.count('--ue-chest-freq'),1)
            args.pop(args.index('--ue-chest-freq')+1);args.remove('--ue-chest-freq')
            self.assertEqual(args,json.loads(dry(ROOT/'run_link_trial.py',BASE).stdout)['arguments'])
        for name in ('radio_session.py','platform_control.py'):
            tree=ast.parse((HERE/name).read_text())
            nodes=[n for n in tree.body if isinstance(n,ast.If) and ast.unparse(n.test)=='a.ue_chest_freq is not None']
            guard=nodes[0]
            a=argparse.Namespace(ue_chest_freq=1,ue_control_reliable=True,ue_sync_iq_gain2=True,ue_prach_linear_amp=128,ue_reference=False,gnb_reference=False,ue_pipeline_variant=None,reference_current_io=False,dpdk_haswell=True,driver='rebuilt',role='ue')
            exec(compile(ast.Module([guard],type_ignores=[]),name,'exec'),{'a':a})
            for key,value in [('ue_control_reliable',False),('ue_prach_linear_amp',None),('ue_reference',True),('ue_pipeline_variant','candidate'),('driver','installed')]+([('role','gnb')] if name=='radio_session.py' else []):
                b=copy.copy(a);setattr(b,key,value)
                with self.assertRaises(AssertionError):exec(compile(ast.Module([guard],type_ignores=[]),name,'exec'),{'a':b})
        tree=ast.parse((HERE/'platform_control.py').read_text())
        forward=next(n for n in ast.walk(tree) if isinstance(n,ast.If) and "a.ue_chest_freq is not None" in ast.unparse(n.test) and "role == 'ue'" in ast.unparse(n.test))
        for role in ('ue','gnb'):
            env={'role':role,'a':argparse.Namespace(ue_chest_freq=1),'command':'start > log'}
            exec(compile(ast.Module([forward],type_ignores=[]),'forward','exec'),env)
            self.assertEqual('--ue-chest-freq 1' in env['command'],role=='ue')

    def test_references_and_missing_profile_refused(self):
        for args in [[],['--gnb-reference'],['--reference-reliable-v2']]:
            r=dry(HERE/'run_link_trial.py',(BASE if args else [])+args+['--ue-chest-freq','1'])
            self.assertNotEqual(r.returncode,0)

    def test_native_argv_gate(self):
        gate=pure_gate();exe='/home/kong/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/nr-uesoftmodem'
        proof={'state_verified':True,'identity':{'pid':9,'start_ticks':10,'main_sha256':'registered'}}
        for value in (0,1):
            manifest={'role':'ue','env':{'DPDKRF_UE_CTRL_RELIABLE':'1'},'command':['taskset','-c','6-11',exe,'--chest-freq',str(value)],'experiment_options':{'ue_chest_freq':value,'ue_sync_iq_gain2':True,'ue_prach_linear_amp':128},'ue_prach_linear_amp':{'main_sha256':'registered'}}
            argv=manifest['command'][3:]
            self.assertTrue(gate(manifest,argv,proof)['state_verified'])
            for change in ('mismatch','duplicate','equals','missing','reference','badproof','hash','badchoice','bool'):
                m=copy.deepcopy(manifest);a=list(argv);p=copy.deepcopy(proof)
                if change=='mismatch':a[-1]=str(1-value)
                elif change=='duplicate':a+=['--chest-freq',str(value)];m['command']=['taskset','-c','6-11',*a]
                elif change=='equals':a=[exe,'--chest-freq='+str(value)];m['command']=['taskset','-c','6-11',*a]
                elif change=='missing':a=[exe];m['command']=['taskset','-c','6-11',*a]
                elif change=='reference':a[0]='/reference/nr-uesoftmodem';m['command']=['taskset','-c','6-11',*a]
                elif change=='badproof':p['state_verified']=False
                elif change=='hash':p['identity']['main_sha256']='other'
                elif change=='badchoice':m['experiment_options']['ue_chest_freq']=2
                elif change=='bool':m['experiment_options']['ue_chest_freq']=True
                with self.subTest(change=change,value=value),self.assertRaises(AssertionError):gate(m,a,p)
            m=copy.deepcopy(manifest);del m['experiment_options']['ue_chest_freq']
            self.assertIsNone(gate(m,argv,proof))

if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    report={'groups':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'passed':result.wasSuccessful(),'scope':'Local AST/parser/argv/forwarding fixtures only; no RF, SSH or production modifications','preview_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in HERE.glob('*.py') if p.name!='test_preview.py'}}
    (HERE/'test-results.json').write_text(json.dumps(report,indent=2)+'\n')
    sys.exit(0 if result.wasSuccessful() else 1)
