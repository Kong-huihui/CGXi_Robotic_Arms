"""Four-file registry/helper transaction model; no SSH, RF or production paths."""
from pathlib import Path
import importlib.util,json,tempfile,unittest
from unittest.mock import patch
class RegistryTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name).resolve()
  spec=importlib.util.spec_from_file_location('fo_registry_fixture',Path(__file__).with_name('register_candidates.py'))
  self.m=m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);oldroot=m.ROOT;m.ROOT=root
  for name in ('OP','ASSETS','SYNC','PRACH','FO','HELPER','MAIN','SOURCE','HEADER','RECEIPT','BACKUP'):
   setattr(m,name,root/getattr(m,name).relative_to(oldroot))
  m.ASSETS.mkdir(parents=True);m.SYNC.parent.mkdir(parents=True);m.HELPER.parent.mkdir(parents=True)
  files={}
  for name,h in m.FILES.items():
   p=root/Path(name).relative_to(oldroot);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(('new '+str(p.relative_to(root))).encode());files[str(p)]=m.sha(p)
  m.FILES=files;m.NEW_MAIN=m.sha(m.MAIN);m.OLD_MAIN=m.digest(b'old main');m.OLD_SOURCE=m.digest(b'old common source')
  for p,mode in ((m.SYNC,'sync-private-copy-x2-business-rx1'),(m.PRACH,'prach-digital-reference-v1')):
   p.write_bytes(m.encoded({'schema':1,'mode':mode,'files':{str(m.MAIN):m.OLD_MAIN},'unchanged':'yes'}))
  m.HELPER.write_bytes(('sealed main '+m.OLD_MAIN+' and no other changes').encode())
  new=m.HELPER.read_bytes().replace(m.OLD_MAIN.encode(),m.NEW_MAIN.encode());(m.ASSETS/'ue_prach_linear_amp.py').write_bytes(new)
  m.NEW_HELPER_SHA=m.digest(new);m.OLD_HASH={str(p):m.sha(p) for p in (m.SYNC,m.PRACH,m.HELPER)}
  m.verify_installed=lambda:None;m.idle=lambda:None
  self.chown=patch.object(m.os,'chown',lambda *a:None,create=True);self.chown.start()
 def tearDown(self):self.chown.stop();self.tmp.cleanup()
 def main_restore(self):
  m=self.m;m.MAIN.write_bytes(b'old main');m.SOURCE.write_bytes(b'old common source');m.HEADER.unlink()
 def assert_old(self):
  m=self.m
  for name,h in m.OLD_HASH.items():self.assertEqual(m.sha(Path(name)),h)
  self.assertFalse(m.FO.exists())
 def test_inspect_is_read_only(self):
  m=self.m;before={str(p):m.sha(p) for p in m.ROOT.rglob('*') if p.is_file()};m.inspect()
  self.assertEqual(before,{str(p):m.sha(p) for p in m.ROOT.rglob('*') if p.is_file()})
 def test_only_main_changes_in_two_registries(self):
  m=self.m;before={p:json.loads(p.read_bytes()) for p in (m.SYNC,m.PRACH)};m.apply()
  for p,old in before.items():
   after=json.loads(p.read_bytes());after['files'][str(m.MAIN)]=m.OLD_MAIN;self.assertEqual(after,old)
  self.assertEqual(json.loads(m.FO.read_bytes())['files'],m.FILES);self.assertEqual(m.sha(m.HELPER),m.NEW_HELPER_SHA)
 def test_exact_registry_rollback_before_main_restore(self):
  m=self.m;before={p:m.metadata(p) for p in (m.SYNC,m.PRACH,m.HELPER)};m.apply();m.restore();self.assert_old()
  for p,old in before.items():
   for k in ('sha256','mode','uid','gid','mtime_ns'):self.assertEqual(m.metadata(p)[k],old[k])
 def test_wrong_main_first_order_refused(self):
  m=self.m;m.apply();self.main_restore()
  with self.assertRaises(AssertionError):m.restore()
 def test_partial_atomic_failures_restore_all(self):
  # Each target is a separate test subcase and distinct local fixture.
  for name in ('SYNC','PRACH','HELPER','FO'):
   with self.subTest(target=name):
    if name!='SYNC':self.tearDown();self.setUp()
    m=self.m;target=getattr(m,name);real=m.atomic;fired=[False]
    def fail(path,*args,**kwargs):
     if path==target and not fired[0]:fired[0]=True;raise RuntimeError('injected')
     return real(path,*args,**kwargs)
    m.atomic=fail
    with self.assertRaises(RuntimeError):m.apply()
    self.assert_old();self.assertEqual(json.loads(m.RECEIPT.read_bytes())['status'],'registries_and_helper_rolled_back_exact')
 def test_foreign_live_targets_refused(self):
  for name in ('SYNC','PRACH','HELPER','FO'):
   with self.subTest(target=name):
    if name!='SYNC':self.tearDown();self.setUp()
    m=self.m;m.apply();target=getattr(m,name);target.write_bytes(b'foreign')
    with self.assertRaises(AssertionError):m.restore()
    self.assertEqual(target.read_bytes(),b'foreign')
 def test_backup_tamper_refused(self):
  m=self.m;m.apply();(m.BACKUP/m.HELPER.name).write_bytes(b'tamper')
  with self.assertRaises(AssertionError):m.restore()
 def test_extra_helper_edit_refused_even_if_hash_rebound(self):
  m=self.m;p=m.ASSETS/'ue_prach_linear_amp.py';p.write_bytes(p.read_bytes()+b'\nextra behavior');m.NEW_HELPER_SHA=m.sha(p)
  with self.assertRaises(AssertionError):m.apply()
 def test_existing_fo_registry_refused(self):
  m=self.m;m.FO.write_bytes(b'existing')
  with self.assertRaises(AssertionError):m.apply()
 def test_unknown_source_drift_refused(self):
  m=self.m;m.SOURCE.write_bytes(b'foreign')
  with self.assertRaises(AssertionError):m.apply()
if __name__=='__main__':unittest.main(verbosity=2)
