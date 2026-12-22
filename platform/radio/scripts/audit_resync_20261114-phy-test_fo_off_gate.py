"""Local file-backed /proc fixtures; no SSH, RF or production executable."""
from pathlib import Path
from unittest.mock import patch
import copy,hashlib,json,os,sys,tempfile,unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import verify_ue_control as gate

INIT='FO_PHASE_CONTINUOUS_INIT mode=1 chunk=128 lut_phases=512 immutable_base=1 timestamp_api_unchanged=1\n'

class OffGate(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'owned';self.work=self.root/'private/case'
        self.work.mkdir(parents=True);self.exe=self.root/'ran/build-dpdkrf/nr-uesoftmodem'
        self.exe.parent.mkdir(parents=True);self.exe.write_bytes(b'fixture')
        self.proc=Path(self.tmp.name)/'proc/123';(self.proc/'fd').mkdir(parents=True)
        (self.work/'radio.pid').write_text('123');self.stat(456)
        self.log=self.work/'radio.log';self.log.write_text('ordinary log\n')
        for fd in ('1','2'):os.link(self.log,self.proc/'fd'/fd)
        self.command=['taskset','-c','6-11',str(self.exe),'--test']
        (self.proc/'cmdline').write_bytes(b'\0'.join(x.encode() for x in self.command[3:])+b'\0')
        (self.proc/'environ').write_bytes(b'OTHER=fixture\0')
        s=self.log.stat();self.identity=[s.st_dev,s.st_ino]
        binding={'pid':123,'start_ticks':456,'log_identity':self.identity}
        self.manifest={'command':self.command,'env':{},'experiment_options':{},'ue_software_fo':binding}
        original_resolve=Path.resolve
        def resolve(path,*args,**kwargs):
            if path==self.proc/'exe':return self.exe
            if path==self.proc/'cwd':return self.work
            return original_resolve(path,*args,**kwargs)
        original_path=Path
        def proc_path(value):return self.proc.parent if str(value)=='/proc' else original_path(value)
        self.addCleanup(patch.stopall)
        patch.object(Path,'resolve',resolve).start()
        patch.object(gate,'Path',side_effect=proc_path).start()
    def stat(self,ticks):
        fields=['S']+['0']*18+[str(ticks)];(self.proc/'stat').write_text('123 (fixture actor) '+' '.join(fields))
    def call(self,text=None):return gate.verify_fo_off_live(self.root,self.work,self.manifest,self.log.read_text() if text is None else text)
    def test_bound_off_passes(self):
        row=self.call();self.assertTrue(row['state_verified']);self.assertTrue(row['actual_environment_absent'])
        self.assertEqual(row['identity_scope'],'existing_launch_binding')
    def test_unbound_ordinary_main_current_generation_explicit(self):
        del self.manifest['ue_software_fo'];self.assertEqual(self.call()['identity_scope'],'stable_current_process_generation')
    def test_actual_variable_rejected_including_zero_and_empty(self):
        for value in ('1','0',''):
            with self.subTest(value=value):
                (self.proc/'environ').write_bytes(('OAI_FO_PHASE_CONTINUOUS='+value+'\0').encode())
                self.assertFalse(self.call()['state_verified'])
    def test_similarly_named_variable_not_false_positive(self):
        (self.proc/'environ').write_bytes(b'OTHER_OAI_FO_PHASE_CONTINUOUS=1\0')
        self.assertTrue(self.call()['state_verified'])
    def test_complete_INIT_rejected_even_when_actual_env_absent(self):
        self.log.write_text('prefix '+INIT);row=self.call()
        self.assertFalse(row['state_verified']);self.assertEqual(row['complete_initialization_records'],1)
    def test_ansi_INIT_rejected(self):
        self.log.write_text('\x1b[32m'+INIT+'\x1b[0m');self.assertFalse(self.call()['state_verified'])
    def test_incomplete_record_not_called_complete(self):
        self.log.write_text(INIT.rstrip());self.assertEqual(self.call()['complete_initialization_records'],0)
    def test_latest_bound_log_catches_newly_appended_INIT(self):
        prefix=self.log.read_text();self.log.write_text(prefix+INIT);self.assertFalse(self.call(prefix)['state_verified'])
    def test_wrong_existing_pid_or_start_refused(self):
        for key in ('pid','start_ticks'):
            m=copy.deepcopy(self.manifest);self.manifest['ue_software_fo'][key]+=1
            with self.assertRaises(AssertionError):self.call()
            self.manifest=m
    def test_disagreeing_second_binding_refused(self):
        self.manifest['ue_prach_linear_amp']={**self.manifest['ue_software_fo'],'start_ticks':457}
        with self.assertRaises(AssertionError):self.call()
    def test_changed_generation_during_environment_read_refused(self):
        original=Path.read_bytes
        def reader(path):
            value=original(path)
            if path==self.proc/'environ':self.stat(457)
            return value
        with patch.object(Path,'read_bytes',reader),self.assertRaises(AssertionError):self.call()
    def test_reference_and_variant_not_restricted(self):
        for executable in ('/reference-ue-bin/nr-uesoftmodem','/variants/old/nr-uesoftmodem'):
            self.manifest['command']=['taskset','-c','6-11',executable]
            row=self.call();self.assertTrue(row['state_verified']);self.assertFalse(row['checked'])
    def test_stale_log_excerpt_refused(self):
        with self.assertRaises(AssertionError):self.call('different historical log\n')
    def test_wrong_actual_argv_refused(self):
        (self.proc/'cmdline').write_bytes(b'foreign\0')
        with self.assertRaises(AssertionError):self.call()
    def test_no_manifest_only_off_claim(self):
        self.manifest['env']['OAI_FO_PHASE_CONTINUOUS']='0'
        with self.assertRaises(AssertionError):self.call()

if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(OffGate)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    receipt={'status':'passed' if result.wasSuccessful() else 'failed','groups':result.testsRun,
             'main_helper_before_sha256':'0fd201b684a6a74fad8a7a24fc9d45ae20de107ff017d56ca0b2c0fa5962b7a5',
             'main_helper_sha256':hashlib.sha256((ROOT/'verify_ue_control.py').read_bytes()).hexdigest(),
             'test_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
             'SSH':False,'RF':False,'remote_deployment':False,
             'scope':'Only verify_ue_control.py edited at root. Existing reference/variant guards retain scope; new owned OFF evidence reads actual process environment and bound latest log.'}
    Path(__file__).with_name('fo-off-gate-tests-20261116.json').write_text(json.dumps(receipt,indent=2)+'\n')
    raise SystemExit(0 if result.wasSuccessful() else 1)
