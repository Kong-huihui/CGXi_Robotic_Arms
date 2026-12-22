"""Local filesystem model of exact install/rollback; no SSH, RF or shell calls."""
import hashlib,importlib.util,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

FILE=Path(__file__).with_name('install_candidate_runtime_paths.py')

class Guards(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name).resolve()
        spec=importlib.util.spec_from_file_location('sync_install_fixture',FILE)
        self.m=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.m);m=self.m
        m.R=root;m.B=root/'ran/build-dpdkrf';m.B.mkdir(parents=True)
        m.OP=root/'private/ue-fo-continuous-20261114T110659';(m.OP/'stage').mkdir(parents=True)
        m.SOURCE=root/'ran/openair1/PHY/nr_phy_common/src/nr_phy_common.c';m.SOURCE.parent.mkdir(parents=True)
        m.HEADER=root/'ran/common/utils/oai_fo_phase_continuous.h';m.HEADER.parent.mkdir(parents=True);m.EXE=m.B/'nr-uesoftmodem'
        m.LOWER=root/'lower.so';m.LOWER.write_bytes(b'unchanged lower')
        m.LOWER_SHA=m.sha(m.LOWER)
        before={m.SOURCE:b'old sync source',m.EXE:b'active main with resync'}
        new={'nr_phy_common.c':b'new sync source default off','nr-uesoftmodem':b'new main preserving resync','oai_fo_phase_continuous.h':b'sat16 header'}
        for p,v in before.items():p.write_bytes(v)
        for n,v in new.items():(m.OP/'stage'/n).write_bytes(v)
        m.BEFORE_SOURCE=m.sha(m.SOURCE);m.BEFORE_MAIN=m.sha(m.EXE)
        m.NEW_SOURCE=m.sha(m.OP/'stage/nr_phy_common.c');m.NEW_MAIN=m.sha(m.OP/'stage/nr-uesoftmodem');m.NEW_HEADER=m.sha(m.OP/'stage/oai_fo_phase_continuous.h')
        self.protected=m.B/'original-cache.o';self.protected.write_bytes(b'old cache unchanged')
        (m.OP/'stage/libPHY_NR_UE.a').write_bytes(b'active PHY archive')
        (m.OP/'stage/libnr_phy_common.a').write_bytes(b'isolated archive')
        (m.OP/'stage/nr-ue.c.o').write_bytes(b'verified resync object')
        state={'status':'isolated_built_not_installed','operation':str(m.OP),'protected_unchanged':True,
               'active_private_sync_archive_preserved':True,'active_prach_logic_preserved':True,'active_resync_logic_preserved':True,'baseline_link_sha256':m.BEFORE_MAIN,
               'active_phy_archive_before_sha256':m.sha(m.OP/'stage/libPHY_NR_UE.a'), 'candidate_archive_sha256':m.sha(m.OP/'stage/libnr_phy_common.a'),
               'resync_object_sha256':m.sha(m.OP/'stage/nr-ue.c.o'),'resync_source_sha256':'unchanged-resync',
               'protected':{str(p):m.meta(p) for p in (m.SOURCE,m.EXE,self.protected)}}
        (m.OP/'manifest.json').write_text(json.dumps(state))
        m.BUILD_MANIFEST_SHA=m.sha(m.OP/'manifest.json')
        m.idle=lambda:None
        m.REGISTRY_EXPECTED={};m.BINDINGS_EXPECTED={}
        self.chown=patch.object(m.os,'chown',lambda *a:None,create=True);self.chown.start()

    def tearDown(self):
        self.chown.stop();self.temp.cleanup()

    def test_inspect_no_mutation(self):
        m=self.m;before={str(p):m.sha(p) for p in m.R.rglob('*') if p.is_file()}
        self.assertEqual(m.inspect()['status'],'RF_off_install_plan_verified')
        self.assertEqual(before,{str(p):m.sha(p) for p in m.R.rglob('*') if p.is_file()})

    def test_install_and_exact_restore(self):
        m=self.m;original={p:m.meta(p) for p in (m.SOURCE,m.EXE,self.protected)}
        self.assertEqual(m.install()['status'],'installed_default_off_RF_off')
        self.assertEqual(m.sha(m.EXE),m.NEW_MAIN);self.assertEqual(m.sha(m.HEADER),m.NEW_HEADER)
        self.assertEqual(m.rollback()['status'],'rolled_back_exact')
        self.assertFalse(m.HEADER.exists())
        for p,old in original.items():
            for k in ('sha256','mode','uid','gid','mtime_ns','size'):self.assertEqual(m.meta(p)[k],old[k])

    def test_protected_drift_refuses_install(self):
        m=self.m;self.protected.write_bytes(b'foreign change')
        with self.assertRaises(AssertionError):m.install()
        self.assertEqual(m.sha(m.EXE),m.BEFORE_MAIN)

    def test_partial_failure_auto_rollback(self):
        m=self.m;actual=m.atomic
        def fail_header(src,dst,metadata,restore_time):
            if dst==m.HEADER:raise RuntimeError('injected header write failure')
            return actual(src,dst,metadata,restore_time)
        m.atomic=fail_header
        with self.assertRaises(RuntimeError):m.install()
        self.assertEqual(m.sha(m.SOURCE),m.BEFORE_SOURCE);self.assertEqual(m.sha(m.EXE),m.BEFORE_MAIN)
        self.assertFalse(m.HEADER.exists())
        self.assertEqual(json.loads((m.OP/'install-manifest.json').read_text())['status'],'rolled_back_exact')

    def test_foreign_main_refuses_rollback(self):
        m=self.m;m.install();m.EXE.write_bytes(b'foreign main')
        with self.assertRaises(AssertionError):m.rollback()
        self.assertEqual(m.EXE.read_bytes(),b'foreign main')

    def test_foreign_header_refuses_rollback(self):
        m=self.m;m.install();m.HEADER.write_bytes(b'foreign header')
        with self.assertRaises(AssertionError):m.rollback()
        self.assertEqual(m.HEADER.read_bytes(),b'foreign header')

    def test_archive_tamper_refuses_install(self):
        m=self.m;(m.OP/'stage/libnr_phy_common.a').write_bytes(b'foreign archive')
        with self.assertRaises(AssertionError):m.install()

    def test_existing_header_refuses_overwrite(self):
        m=self.m;m.HEADER.write_bytes(b'existing header')
        with self.assertRaises(AssertionError):m.install()
        self.assertEqual(m.HEADER.read_bytes(),b'existing header')

    def test_second_install_refused(self):
        m=self.m;m.install()
        with self.assertRaises(AssertionError):m.install()

    def test_known_registry_drift_refuses_install(self):
        m=self.m;p=m.R/'configs/one-registry.json';p.parent.mkdir();p.write_bytes(b'known')
        m.REGISTRY_EXPECTED={p.name:m.sha(p)};p.write_bytes(b'foreign')
        with self.assertRaises(AssertionError):m.install()
        self.assertEqual(m.sha(m.EXE),m.BEFORE_MAIN)

    def test_main_rollback_requires_registry_transaction_restored_first(self):
        m=self.m;p=m.R/'configs/one-registry.json';p.parent.mkdir();p.write_bytes(b'old binding')
        m.REGISTRY_EXPECTED={p.name:m.sha(p)};m.install()
        p.write_bytes(b'registry transaction changed binding')
        with self.assertRaises(AssertionError):m.rollback()
        self.assertEqual(m.sha(m.EXE),m.NEW_MAIN)

if __name__=='__main__':unittest.main(verbosity=2)
