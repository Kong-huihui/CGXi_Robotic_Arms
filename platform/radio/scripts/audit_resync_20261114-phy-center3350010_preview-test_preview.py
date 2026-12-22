"""Local config/log/AST fixtures; no launcher body, subprocess radio, or SSH runs."""
from pathlib import Path
import argparse, ast, copy, hashlib, importlib.util, io, json, re, subprocess, sys, tempfile, unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import patch

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT))
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
old=load('old_plan',HERE/'baseline/rf_channel_plan.py')
new=load('new_plan',HERE/'preview/rf_channel_plan.py')
gate=load('preview_control',HERE/'preview/verify_ue_control.py')
fo=load('existing_software_fo',ROOT/'ue_software_fo.py')

def control(nominal,phase='startup',delta=0):
    v={'rx_hz':nominal+delta,'tx_hz':nominal+delta,'rate':1,'rx_gain':[30]*4,'tx_att':[0]*4,'trigger':31}
    return gate.PREFIX+json.dumps({'phase':phase,'expected':v,'observed':copy.deepcopy(v),
        'state_verified':True,'mismatch_mask':0,'queued_target':1,'completed':1})+'\n'

def parser_from_source(path):
    tree=ast.parse(path.read_text());p=argparse.ArgumentParser()
    found=[node for node in ast.walk(tree) if isinstance(node,ast.Call) and
        isinstance(node.func,ast.Attribute) and node.func.attr=='add_argument' and
        any(isinstance(arg,ast.Constant) and arg.value=='--rf-plan' for arg in node.args)]
    assert len(found)==1
    env={'p':p,'NAME':new.NAME,'NAMES':new.NAMES,'IQ_PROBE_PLANS':old.NAMES}
    tree=ast.fix_missing_locations(ast.Module(body=[ast.Expr(value=found[0])],type_ignores=[]))
    exec(compile(tree,str(path),'exec'),env)
    return p

class Preview(unittest.TestCase):
    def test_01_old_plans_exact(self):
        self.assertEqual(new.NAME,old.NAME);self.assertEqual(new.NOMINAL,old.NOMINAL)
        self.assertEqual(new.NAMES[:2],old.NAMES)
        for name in old.NAMES:self.assertEqual(new.values(name),old.values(name))

    def test_02_new_math(self):
        p=new.values(new.CENTER_3350010)
        expected={'nominal_hz':3350010000,'center_arfcn':623334,'point_a_arfcn':620058,
            'point_a_hz':3300870000,'ssb_arfcn':623328,'ssb_hz':3349920000,'gscn':7742,
            'prbs':273,'scs_hz':30000,'offset_to_point_a':252,'k_ssb':6,
            'ssb_start_subcarrier':1515,'first_carrier_offset':2458,'ssb_fft_bin':3973,
            'channel_lower_hz':3300010000,'channel_upper_hz':3400010000}
        for k,v in expected.items():self.assertEqual(p[k],v,k)
        self.assertEqual(p['point_a_hz']-15000-p['channel_lower_hz'],845000)
        self.assertEqual(p['channel_upper_hz']-(p['point_a_hz']+(273*12-1)*30000+15000),875000)

    def test_03_real_config_old_exact(self):
        for name in old.NAMES:
            for basename in ('gnb-273-nea0.conf','gnb-273-nea2.conf'):
                text=(ROOT/'private_snapshots/rf_channel_plan'/basename).read_text()
                self.assertEqual(new.configure_gnb(text,name),old.configure_gnb(text,name))

    def test_04_real_new_config(self):
        text=(ROOT/'private_snapshots/rf_channel_plan/gnb-273-nea2.conf').read_text()
        actual=new.configure_gnb(text,new.CENTER_3350010)
        p=new.validate_gnb(actual,new.CENTER_3350010)
        self.assertEqual(new.field(actual,'dl_absoluteFrequencyPointA'),620058)
        self.assertEqual(new.field(actual,'absoluteFrequencySSB'),623328)
        self.assertEqual(new.field(actual,'initialDLBWPlocationAndBandwidth'),1099)
        self.assertEqual(new.field(actual,'initialULBWPlocationAndBandwidth'),1099)
        self.assertEqual(p['ssb_start_subcarrier'],252*6+6//2)
        # Existing index12 table13-4 remains fully inside the 273PRB BWP.
        self.assertEqual((252//2-16,252//2-16+48-1),(110,157))
        self.assertEqual((1515//12, (1515+239)//12),(126,146))

    def test_05_config_rejects_mutations(self):
        text=(ROOT/'private_snapshots/rf_channel_plan/gnb-273-nea2.conf').read_text()
        for bad in (text+'\nul_absoluteFrequencyPointA=620058;\n',
                    text+'\nabsoluteFrequencySSB=623232;\n',text.replace('= 620016;','= 620018;')):
            with self.assertRaises(AssertionError):new.configure_gnb(bad,new.CENTER_3350010)
        configured=new.configure_gnb(text,new.CENTER_3350010)
        with self.assertRaises(AssertionError):new.validate_gnb(configured,new.NAME)

    def test_06_binding_and_unknown_rejected(self):
        b=new.manifest_binding(new.CENTER_3350010)
        self.assertEqual(new.verify_binding(b),3350010000)
        for key in ('nominal_hz','point_a_arfcn','ssb_start_subcarrier','offset_to_point_a','k_ssb'):
            bad=copy.deepcopy(b);bad[key]+=1
            with self.assertRaises(AssertionError):new.verify_binding(bad)
        with self.assertRaises(KeyError):new.values('arbitrary-frequency')
        with self.assertRaises(AssertionError):new.verify_binding(old.manifest_binding())

    def test_07_old_new_control_and_bounds(self):
        for n in (3349380000,3350820000,3350010000):
            for delta in (-380000,0,420000):
                text=control(n)+control(n,'frequency',delta)+f'1freq = {n+delta} {n+delta}\n'
                self.assertTrue(gate.verify(text,nominal_hz=n)['state_verified'])
            for delta in (-380001,420001):
                text=control(n)+control(n,'frequency',delta)+f'1freq = {n+delta} {n+delta}\n'
                self.assertFalse(gate.verify(text,nominal_hz=n)['state_verified'])
        with self.assertRaises(AssertionError):gate.verify('',nominal_hz=3350000000)

    def test_08_software_fo_nominal_only(self):
        for n in (3349380000,3350820000,3350010000):
            base=control(n)+'DPDKRF_RX_SCALE shift=1\nGot synch: hw_slot_offset 0, carrier off -400 Hz\n'
            self.assertTrue(fo.verify_nominal_log(base,gate.verify,n)['state_verified'])
            reset=base+f'1freq = {n} {n}\n'+control(n,'frequency')
            self.assertTrue(fo.verify_nominal_log(reset,gate.verify,n)['state_verified'])
            for bad in (base+f'1freq = {n} {n}\n',
                        base+f'1freq = {n+1} {n+1}\n'+control(n,'frequency',1),
                        base.replace('shift=1','shift=2')):
                self.assertFalse(fo.verify_nominal_log(bad,gate.verify,n)['state_verified'])

    def test_09_actual_ue_argument_expression_and_fo_manifest(self):
        tree=ast.parse((ROOT/'radio_session.py').read_text())
        nodes=[node for node in ast.walk(tree) if isinstance(node,ast.Assign) and
            any(isinstance(t,ast.Name) and t.id=='args' for t in node.targets) and
            isinstance(node.value,ast.List) and any(isinstance(e,ast.Constant) and e.value=='-C' for e in node.value.elts)]
        self.assertEqual(len(nodes),1)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();work=root/'private/test';work.mkdir(parents=True)
            exe=root/'ran/build-dpdkrf/nr-uesoftmodem';exe.parent.mkdir(parents=True);exe.write_bytes(b'not-executed')
            channel=new.values(new.CENTER_3350010)
            a=SimpleNamespace(rxgain=30,txgain=0,ue_worker_profile='e6',pcore_workers=False,ue_wide_cpus=True)
            ns={'a':a,'root':root,'channel':channel}
            exec(compile(ast.Module(body=nodes,type_ignores=[]),'actual-radio-args','exec'),ns)
            args=ns['args']+['--cont-fo-comp','1','--loader.oai_device.shlibpath',str(exe.parent)]
            self.assertEqual(fo.one_option(args,'-C'),'3350010000')
            self.assertEqual(fo.one_option(args,'--ssb'),'1515')
            self.assertEqual(fo.one_option(args,'-r'),'273')
            m={'role':'ue','experiment_options':{'ue_software_fo':True},'rf_channel_plan':new.manifest_binding(new.CENTER_3350010),
               'command':['taskset','-c','6-11',str(exe)]+args,
               'env':{'DPDKRF_UE_CTRL_RELIABLE':'1','DPDKRF_RX_SHIFT':'1'},
               'files':{str(exe):hashlib.sha256(exe.read_bytes()).hexdigest()}}
            with patch.object(fo,'ROOT',root),patch.object(fo,'verify_binding',new.verify_binding):
                self.assertEqual(fo.validate_manifest(root,work,m),exe)
                for option in ('-C','--ssb','-r'):
                    bad=copy.deepcopy(m);bad['command'][bad['command'].index(option)+1]='0'
                    with self.assertRaises(AssertionError):fo.validate_manifest(root,work,bad)

    def test_10_all_launcher_choices_default(self):
        for name in ('radio_session.py','platform_control.py','run_link_trial.py','run_communication_profile.py'):
            p=parser_from_source(ROOT/name)
            self.assertEqual(p.parse_args([]).rf_plan,old.NAME)
            for plan in new.NAMES:self.assertEqual(p.parse_args(['--rf-plan',plan]).rf_plan,plan)

    def test_11_old_iq_binary_scope(self):
        p=parser_from_source(HERE/'preview/run_iq_inspection.py')
        for plan in old.NAMES:self.assertEqual(p.parse_args(['--rf-plan',plan]).rf_plan,plan)
        with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):p.parse_args(['--rf-plan',new.CENTER_3350010])

    def test_12_patch_and_llr_v7_both_orders(self):
        patchfile=HERE/'center3350010.patch'
        llr=ROOT/'audit_resync_20261114/phy/llr_replay/integration_20261116_v7/launcher-capture.patch'
        files=set(re.findall(r'^\+\+\+ b/(.+)$',patchfile.read_text()+llr.read_text(),re.M))
        for order in ((patchfile,llr),(llr,patchfile)):
            with tempfile.TemporaryDirectory() as td:
                work=Path(td)
                for name in files:(work/name).write_text((ROOT/name).read_text(),encoding='utf-8',newline='\n')
                for item in order:
                    subprocess.run(['git','apply','--check',str(item)],cwd=work,check=True,capture_output=True)
                    subprocess.run(['git','apply',str(item)],cwd=work,check=True,capture_output=True)
                for name in files:compile((work/name).read_text(),name,'exec')
                self.assertIn('3350010000',(work/'verify_ue_control.py').read_text())
                self.assertIn('private_llr',(work/'verify_ue_control.py').read_text())

    def test_13_root_and_binary_guards_untouched(self):
        d=json.loads((HERE/'delivery.json').read_text())
        for name,record in d['files'].items():
            self.assertEqual(hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),record['root_bytes_sha256'])
        for name,digest in d['inspected_unmodified'].items():
            self.assertEqual(hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),digest,name)
        self.assertEqual(set(d['files']),{'rf_channel_plan.py','verify_ue_control.py','run_iq_inspection.py'})

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Preview))
    report={'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),
            'passed':result.wasSuccessful(),'scope':'Only local AST/config/log/file fixtures; no radio or remote execution'}
    (HERE/'test-results.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
