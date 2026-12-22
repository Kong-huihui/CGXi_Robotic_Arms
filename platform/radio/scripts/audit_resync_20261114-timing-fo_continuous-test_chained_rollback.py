"""Execute both real transaction helpers against one synthetic filesystem.

No network/RF. Checks the documented registry-first rollback ordering and full
source/main/header/registry/helper metadata restoration across both receipts.
"""
from pathlib import Path
import importlib.util,json,unittest
import test_install_guards as install_fixture
HERE=Path(__file__).resolve().parent
class ChainedRollback(unittest.TestCase):
 def setUp(self):
  self.fixture=install_fixture.Guards();self.fixture.setUp();self.i=i=self.fixture.m
  spec=importlib.util.spec_from_file_location('chained_registry',HERE/'register_candidates.py')
  self.r=r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
  oldroot=r.ROOT;original_files=dict(r.FILES)
  redirect={str(r.MAIN):i.EXE,str(r.SOURCE):i.SOURCE,str(r.HEADER):i.HEADER}
  r.ROOT=i.R;r.OP=i.OP;r.ASSETS=i.OP/'registry-assets';r.ASSETS.mkdir()
  for name in ('SYNC','PRACH','FO','HELPER'):
   setattr(r,name,i.R/getattr(r,name).relative_to(oldroot))
  r.MAIN=i.EXE;r.SOURCE=i.SOURCE;r.HEADER=i.HEADER
  r.RECEIPT=i.OP/'registry-update-manifest.json';r.BACKUP=i.OP/'before-registry-update'
  r.OLD_MAIN=i.BEFORE_MAIN;r.NEW_MAIN=i.NEW_MAIN;r.OLD_SOURCE=i.BEFORE_SOURCE;r.BUILD_SHA=i.BUILD_MANIFEST_SHA
  r.FILES={}
  for name in original_files:
   path=redirect.get(name,i.R/Path(name).relative_to(oldroot))
   if path==i.EXE:h=i.NEW_MAIN
   elif path==i.SOURCE:h=i.NEW_SOURCE
   elif path==i.HEADER:h=i.NEW_HEADER
   else:
    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(('preserved '+path.name).encode());h=i.sha(path)
   r.FILES[str(path)]=h
  r.SYNC.parent.mkdir(exist_ok=True);r.HELPER.parent.mkdir(exist_ok=True)
  for path,mode in ((r.SYNC,'sync-private-copy-x2-business-rx1'),(r.PRACH,'prach-digital-reference-v1')):
   path.write_bytes(r.encoded({'schema':1,'mode':mode,'files':{str(i.EXE):i.BEFORE_MAIN},'keep':'exact'}))
  r.HELPER.write_bytes(('only main '+i.BEFORE_MAIN).encode())
  new=r.HELPER.read_bytes().replace(i.BEFORE_MAIN.encode(),i.NEW_MAIN.encode())
  (r.ASSETS/'ue_prach_linear_amp.py').write_bytes(new);r.NEW_HELPER_SHA=r.digest(new)
  r.OLD_HASH={str(path):r.sha(path) for path in (r.SYNC,r.PRACH,r.HELPER)}
  i.REGISTRY_EXPECTED={path.name:r.sha(path) for path in (r.SYNC,r.PRACH)}
  i.BINDINGS_EXPECTED={r.HELPER.name:r.sha(r.HELPER)}
  def verify():
   i.built();state=json.loads((i.OP/'install-manifest.json').read_bytes())
   assert state['status']=='installed_default_off_RF_off' and state['protected_unchanged']
  r.verify_installed=verify;r.idle=lambda:None
  self.before={p:i.meta(p) for p in (i.SOURCE,i.EXE,self.fixture.protected,r.SYNC,r.PRACH,r.HELPER)}
 def tearDown(self):self.fixture.tearDown()
 def assert_restored(self):
  i=self.i;r=self.r
  for path,old in self.before.items():
   current=i.meta(path)
   for key in ('sha256','size','mode','uid','gid','mtime_ns'):self.assertEqual(current[key],old[key],(str(path),key))
  self.assertFalse(i.HEADER.exists());self.assertFalse(r.FO.exists())
 def test_full_chain_registry_first_rollback(self):
  i=self.i;r=self.r;i.install();r.apply()
  with self.assertRaises(AssertionError):i.rollback() # wrong main-first order must refuse
  self.assertEqual(i.sha(i.EXE),i.NEW_MAIN)
  r.restore();self.assertEqual(i.sha(i.EXE),i.NEW_MAIN)
  i.rollback();self.assert_restored()
  self.assertEqual(json.loads((i.OP/'install-manifest.json').read_bytes())['status'],'rolled_back_exact')
  self.assertEqual(json.loads(r.RECEIPT.read_bytes())['status'],'registries_and_helper_rolled_back_exact')
  r.restore() # idempotent verifier after main has also returned to baseline
  self.assert_restored()
 def test_registry_failure_then_main_rollback(self):
  i=self.i;r=self.r;i.install();real=r.atomic;fired=[False]
  def fail(path,*args,**kwargs):
   if path==r.FO and not fired[0]:fired[0]=True;raise RuntimeError('last target failed')
   return real(path,*args,**kwargs)
  r.atomic=fail
  with self.assertRaises(RuntimeError):r.apply()
  i.rollback();self.assert_restored()
 def test_foreign_binding_blocks_both_and_is_not_overwritten(self):
  i=self.i;r=self.r;i.install();r.apply();r.HELPER.write_bytes(b'foreign binding')
  with self.assertRaises(AssertionError):r.restore()
  with self.assertRaises(AssertionError):i.rollback()
  self.assertEqual(r.HELPER.read_bytes(),b'foreign binding');self.assertEqual(i.sha(i.EXE),i.NEW_MAIN)
if __name__=='__main__':unittest.main(verbosity=2)
