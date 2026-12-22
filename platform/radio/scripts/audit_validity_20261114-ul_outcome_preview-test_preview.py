import argparse,ast,contextlib,copy,hashlib,importlib.util,io,json,os,re,sys,tempfile,types,unittest
from pathlib import Path
import subprocess
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];sys.path.insert(0,str(ROOT))
from rf_channel_plan import NAME,NAMES,values
spec=importlib.util.spec_from_file_location('ul_gate',HERE.parent/'gnb_ul_outcome_diag.py');gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate)
def tree(n):return ast.parse((HERE/n).read_text(encoding='utf8'))
def execute(nodes,e):exec(compile(ast.Module(nodes,type_ignores=[]),'fixture','exec'),e)
def parser(name):
    nodes=[];start=False
    for n in tree(name).body:
        if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='p' for x in n.targets):start=True
        if start:
            if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='a' for x in n.targets):break
            nodes.append(n)
    e={'argparse':argparse,'NAME':NAME,'NAMES':NAMES,'__doc__':'fixture'};execute(nodes,e);return e['p']
def dry(path,extra):
    return subprocess.run([sys.executable,str(path),'ul_outcome_fixture','--software-fo','--fixed-rx-shift','1','--ue-sync-iq-gain2','--prach-linear-amp','128','--rlc-poll-stage','rlc-poll-highest-v2-fixture',*extra,'--dry-run'],cwd=ROOT,env={**os.environ,'PYTHONPATH':str(ROOT)},capture_output=True,text=True)

class Tests(unittest.TestCase):
    def test_parser_default_and_actual_forward(self):
        for n,b in [('radio_session.py',['gnb','fixture']),('platform_control.py',['start','fixture']),('run_link_trial.py',['fixture'])]:
            p=parser(n);self.assertFalse(p.parse_args(b).gnb_ul_outcome_diag);self.assertTrue(p.parse_args(b+['--gnb-ul-outcome-diag']).gnb_ul_outcome_diag)
        old=dry(ROOT/'run_link_trial.py',[]);new=dry(HERE/'run_link_trial.py',[])
        self.assertEqual((old.returncode,new.returncode),(0,0));self.assertEqual(json.loads(old.stdout),json.loads(new.stdout))
        on=dry(HERE/'run_link_trial.py',['--gnb-ul-outcome-diag']);self.assertEqual(on.returncode,0,on.stderr)
        args=json.loads(on.stdout)['arguments'];self.assertEqual(args.count('--gnb-ul-outcome-diag'),1);args.remove('--gnb-ul-outcome-diag');self.assertEqual(args,json.loads(old.stdout)['arguments'])
    def test_env_cleared_and_role_guards(self):
        nodes=tree('radio_session.py').body
        scrub=next(n for n in nodes if isinstance(n,ast.Expr) and ast.unparse(n)=="env.pop('OAI_UL_OUTCOME_DIAG', None)")
        enable=next(n for n in nodes if isinstance(n,ast.If) and ast.unparse(n.test)=='a.gnb_ul_outcome_diag' and any(isinstance(x,ast.Assign) and 'env[' in ast.unparse(x) for x in n.body))
        for on in (False,True):
            e={'env':{gate.ENV:'1'},'a':argparse.Namespace(gnb_ul_outcome_diag=on)};execute([scrub,enable],e);self.assertEqual(e['env'].get(gate.ENV),'1' if on else None)
        for name in ('radio_session.py','platform_control.py'):
            guard=next(n for n in tree(name).body if isinstance(n,ast.If) and ast.unparse(n.test)=='a.gnb_ul_outcome_diag')
            a=argparse.Namespace(gnb_ul_outcome_diag=True,role='gnb',gnb_rlc_poll_stage='registered',gnb_reference=False,ue_reference=False,reference_current_io=False,driver='rebuilt',dpdk_haswell=True,rf_plan=NAME)
            execute([guard],{'a':a,'values':values})
            for key,value in [('gnb_rlc_poll_stage',None),('gnb_reference',True),('ue_reference',True),('driver','installed'),('rf_plan',NAMES[1])]+([('role','ue')] if name=='radio_session.py' else []):
                b=copy.copy(a);setattr(b,key,value)
                with self.assertRaises(AssertionError):execute([guard],{'a':b,'values':values})
    def test_exact_init_and_truncation(self):
        good=(gate.INIT+'\n').encode()
        self.assertTrue(gate.verify_init(good)['initialized']);self.assertTrue(gate.verify_init(b'\x1b[0m'+good.replace(b'\n',b'\r\n'))['initialized'])
        for bad in (b'',good[:-1],good+good,good.replace(b'enabled=1',b'enabled=0'),good.replace(b'5000',b'5001'),b'forged '+good,good.replace(b'export=atexit',b'export=atexit extra=1')):
            with self.assertRaises((AssertionError,UnicodeError)):gate.verify_init(bad)
    def test_shutdown_parser_and_not_cleanup_gate(self):
        raw=(gate.INIT+'\nOAI_UL_OUTCOME_FINAL schema=1 calls=5002 invalid=0 warmup_calls=5000 failures_saved=1 successes_saved=1 scope=shutdown_snapshot\nOAI_UL_OUTCOME_BUCKET window=all parity=1 slot=19 round=0 ok=4502 fail=500 dtx=0\nOAI_UL_OUTCOME_BUCKET window=after5000 parity=1 slot=19 round=0 ok=1 fail=1 dtx=0\n').encode()
        got=gate.parse_shutdown(raw);self.assertTrue(got['aggregate_snapshot_coherent']);self.assertFalse(got['cleanup_gate']);self.assertEqual(got['totals']['after5000']['fail'],1)
        for bad in (raw[:-1],raw.replace(b'slot=19',b'slot=20'),raw+raw.splitlines(keepends=True)[2],raw.replace(b'failures_saved=1',b'failures_saved=101')):
            with self.assertRaises(AssertionError):gate.parse_shutdown(bad)
        # A non-simultaneous shutdown count mismatch is explicitly reported, not hidden.
        self.assertFalse(gate.parse_shutdown(raw.replace(b'calls=5002',b'calls=5003'))['aggregate_snapshot_coherent'])
    def test_live_additional_bindings_after_existing_rlc_gate(self):
        # The existing RLC gate is independently tested; this fixture tests the extra checks only.
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);work=root/'private/case';work.mkdir(parents=True);main=root/'nr-softmodem';main.write_bytes(b'main')
            source=root/'source.c';source.write_bytes(b'source');header=root/'header.h';header.write_bytes(b'header')
            fakeproc=root/'proc/123';fakeproc.mkdir(parents=True);(fakeproc/'fd').mkdir();log=work/'radio.log';log.write_bytes((gate.INIT+'\n').encode());(work/'radio.pid').write_text('123')
            (fakeproc/'stat').write_text('123 (radio) '+' '.join(['S','1']+['0']*17+['99']))
            (fakeproc/'environ').write_bytes((gate.ENV+'=1\0').encode());(fakeproc/'exe').hardlink_to(main);(fakeproc/'cwd').mkdir()
            for fd in ('1','2'):(fakeproc/'fd'/fd).hardlink_to(log)
            sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
            prior={'state_verified':True,'executable_sha256':sha(main),'pid':123,'start_ticks':99,'log_identity':gate.identity(log.stat())}
            fake_rlc=types.SimpleNamespace(verify_live=lambda *args:prior)
            Path0=Path;resolve0=Path.resolve
            def resolved(p,*args,**kwargs):
                if p==fakeproc/'exe':return main
                if p==fakeproc/'cwd':return work
                return resolve0(p,*args,**kwargs)
            def path(value):return root/'proc' if str(value)=='/proc' else Path0(value)
            with patch.object(Path,'resolve',resolved),patch.object(gate,'ROOT',root),patch.object(gate,'MAIN',main),patch.object(gate,'EXPECTED_MAIN_SHA256',sha(main)),patch.object(gate,'EXPECTED_FILES',{str(source):sha(source),str(header):sha(header)}),patch.object(gate,'Path',path),patch.dict(sys.modules,{'verify_gnb_rlc_poll':fake_rlc}):
                m={'role':'gnb','command':['taskset','-c','8-15',str(main)],'files':{str(main):sha(main)},'env':{gate.ENV:'1'},'experiment_options':{'gnb_ul_outcome_diag':True}}
                m['gnb_ul_outcome_diag']=gate.launch_binding(root,work,m)
                self.assertTrue(gate.verify_live(root,work,m)['state_verified'])
                for bad in ('env_missing','env_duplicate','pid','source','binding','init'):
                    oldenv=(fakeproc/'environ').read_bytes();oldlog=log.read_bytes();oldsource=source.read_bytes();mm=copy.deepcopy(m)
                    if bad=='env_missing':(fakeproc/'environ').write_bytes(b'')
                    elif bad=='env_duplicate':(fakeproc/'environ').write_bytes(oldenv+oldenv)
                    elif bad=='pid':(work/'radio.pid').write_text('124')
                    elif bad=='source':source.write_bytes(b'changed')
                    elif bad=='binding':mm['gnb_ul_outcome_diag']['helper_sha256']='forged'
                    elif bad=='init':log.write_bytes(oldlog[:-1])
                    with self.subTest(bad=bad),self.assertRaises(AssertionError):gate.verify_live(root,work,mm)
                    (fakeproc/'environ').write_bytes(oldenv);log.write_bytes(oldlog);source.write_bytes(oldsource);(work/'radio.pid').write_text('123')

if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (HERE/'test-results.json').write_text(json.dumps({'groups':r.testsRun,'passed':r.wasSuccessful(),'failures':len(r.failures),'errors':len(r.errors),'helper_sha256':hashlib.sha256((HERE.parent/'gnb_ul_outcome_diag.py').read_bytes()).hexdigest(),'scope':'Local parser/AST/default forwarding/config and fake-proc additional checks. Existing RLC identity gate is reused, not replaced. No SSH/RF.'},indent=2)+'\n')
    raise SystemExit(0 if r.wasSuccessful() else 1)
