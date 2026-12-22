"""Local transaction/failure model only; no network, RF or production files."""
from pathlib import Path
import importlib.util,json,tempfile,unittest
from unittest.mock import patch

class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name).resolve()
        spec=importlib.util.spec_from_file_location('registry_fixture',Path(__file__).with_name('register_candidates.py'))
        self.m=m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        oldroot=m.ROOT;m.ROOT=root
        for name in ('OP','SYNC','PRACH','RECEIPT','BACKUP','MAIN','PRACH_SOURCE','PRACH_HEADER'):
            setattr(m,name,root/getattr(m,name).relative_to(oldroot))
        m.OP.mkdir(parents=True);m.SYNC.parent.mkdir(parents=True)
        files={}
        for name,h in m.FILES.items():
            p=root/Path(name).relative_to(oldroot);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(('new '+p.name).encode());files[str(p)]=m.sha(p)
        m.FILES=files;m.NEW_MAIN=m.sha(m.MAIN);m.OLD_MAIN=m.digest(b'old main');m.OLD_SOURCE=m.digest(b'old prach')
        original={'schema':1,'mode':'sync-private-copy-x2-business-rx1','gain':2,'files':{str(m.MAIN):m.OLD_MAIN},'unchanged':'yes'}
        m.SYNC.write_bytes(m.encoded(original));m.OLD_SYNC_SHA=m.sha(m.SYNC)
        m.verify_build=lambda:None;m.idle=lambda:None
        self.chown=patch.object(m.os,'chown',lambda *a:None,create=True);self.chown.start()
    def tearDown(self):self.chown.stop();self.tmp.cleanup()
    def main_restore(self):
        m=self.m;m.MAIN.write_bytes(b'old main');m.PRACH_SOURCE.write_bytes(b'old prach');m.PRACH_HEADER.unlink()
    def test_inspect_no_changes(self):
        m=self.m;old={str(p):m.sha(p) for p in m.ROOT.rglob('*') if p.is_file()};m.inspect()
        self.assertEqual(old,{str(p):m.sha(p) for p in m.ROOT.rglob('*') if p.is_file()})
    def test_two_registries_and_only_sync_main_changed(self):
        m=self.m;old=json.loads(m.SYNC.read_bytes());m.apply();new=json.loads(m.SYNC.read_bytes())
        new['files'][str(m.MAIN)]=m.OLD_MAIN;self.assertEqual(new,old)
        self.assertEqual(json.loads(m.PRACH.read_bytes())['files'],m.FILES)
    def test_rollback_after_exact_main_restore(self):
        m=self.m;old=m.metadata(m.SYNC);m.apply();self.main_restore();m.restore()
        actual=m.metadata(m.SYNC)
        for k in ('sha256','mode','uid','gid','mtime_ns'):self.assertEqual(actual[k],old[k])
        self.assertFalse(m.PRACH.exists())
    def test_rollback_refuses_before_main_restore(self):
        m=self.m;m.apply()
        with self.assertRaises(AssertionError):m.restore()
    def test_partial_write_failure_auto_restore(self):
        m=self.m;real=m.atomic
        def fail(path,*args,**kw):
            if path==m.PRACH:raise RuntimeError('injected')
            return real(path,*args,**kw)
        m.atomic=fail
        with self.assertRaises(RuntimeError):m.apply()
        self.assertEqual(m.sha(m.SYNC),m.OLD_SYNC_SHA);self.assertFalse(m.PRACH.exists())
        self.assertEqual(json.loads(m.RECEIPT.read_bytes())['status'],'registries_rolled_back_exact')
    def test_foreign_sync_refuses_rollback(self):
        m=self.m;m.apply();self.main_restore();m.SYNC.write_bytes(b'foreign')
        with self.assertRaises(AssertionError):m.restore()
        self.assertEqual(m.SYNC.read_bytes(),b'foreign')
    def test_foreign_prach_refuses_rollback(self):
        m=self.m;m.apply();self.main_restore();m.PRACH.write_bytes(b'foreign')
        with self.assertRaises(AssertionError):m.restore()
    def test_prior_prach_registry_refuses_install(self):
        m=self.m;m.PRACH.write_bytes(b'existing')
        with self.assertRaises(AssertionError):m.apply()
    def test_backup_tamper_refuses_rollback(self):
        m=self.m;m.apply();self.main_restore();(m.BACKUP/m.SYNC.name).write_bytes(b'tamper')
        with self.assertRaises(AssertionError):m.restore()
    def test_source_drift_refuses_register(self):
        m=self.m;m.PRACH_SOURCE.write_bytes(b'foreign source')
        with self.assertRaises(AssertionError):m.apply()
if __name__=='__main__':unittest.main(verbosity=2)
