"""Local filesystem fault tests. Never opens SSH, runs builds or starts RF."""
from pathlib import Path
import importlib.util, json, tempfile, unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent

class Chain(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name).resolve()
        spec=importlib.util.spec_from_file_location('tx_fixture',HERE/'transaction.py')
        self.t=m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);m.ROOT=root
        self.root=root;self.op=root/'private/reestab-xer-test';self.stage=self.op/'stage';self.stage.mkdir(parents=True)
        self.deliver=self.op/'xer-delivery';self.deliver.mkdir()
        for rel in (m.MAIN,m.SOURCE)+m.OLD_BINDINGS+m.NEW_BINDINGS:(root/rel).parent.mkdir(parents=True,exist_ok=True)
        for rel in (m.MAIN,m.SOURCE)+m.OLD_BINDINGS:(root/rel).write_bytes(('old '+rel).encode())
        main={}
        for rel in (m.MAIN,m.SOURCE):
            asset=self.stage/Path(rel).name;asset.write_bytes(('new '+rel).encode())
            main[rel]={'before':m.sha(root/rel) if (root/rel).exists() else None,'after':m.sha(asset),'asset':str(asset)}
        m.BASE_MAIN=main[m.MAIN]['before'];m.SOURCE_OLD=main[m.SOURCE]['before'];m.SOURCE_NEW=main[m.SOURCE]['after']
        bindings={}
        for rel in m.OLD_BINDINGS+m.NEW_BINDINGS:
            asset=self.deliver/'assets'/rel;asset.parent.mkdir(parents=True,exist_ok=True);asset.write_bytes(('new '+rel).encode())
            bindings[rel]={'before':m.sha(root/rel) if (root/rel).exists() else None,'after':m.sha(asset),'asset':str(asset)}
        self.cache=root/'ran/build-dpdkrf/unchanged.o';self.cache.write_bytes(b'protected cache')
        self.foreign_registry=root/'configs/other-registry.json';self.foreign_registry.write_bytes(b'untouched unrelated registry')
        built={'status':'isolated_built_not_installed','operation':str(self.op),'active_main':m.BASE_MAIN,'baseline_link_sha256':m.BASE_MAIN,
               'protected_unchanged':True,'production_changes':False,'RF_started':False,'candidate_main_sha256':main[m.MAIN]['after'],
               'changed_archive_members':['asn1_msg.c.o'],'archive_member':'asn1_msg.c.o','source_before_sha256':m.SOURCE_OLD,'source_candidate_sha256':m.SOURCE_NEW,
               'full_ninja_executed':False,'default_capture_enabled':False,
               'archive_members':{**{'member'+str(i):{'before':'same','after':'same'} for i in range(42)},'nr_dlsch_decoding.c.o':{'before':'old','after':'new'}},
               'protected':{str(p):m.metadata(p) for p in (root/m.MAIN,root/m.SOURCE,self.cache,*[root/x for x in m.OLD_BINDINGS])}}
        (self.op/'built-manifest.json').write_bytes(m.encoded(built))
        self.plan={'schema':1,'mode':'receipt-sealed-reestab-xer-v1','operation':str(self.op),'main_before':m.BASE_MAIN,
                   'candidate_main':main[m.MAIN]['after'],'main_files':main,'bindings':bindings,'preserved_files':{},
                   'build_receipt_sha256':m.sha(self.op/'built-manifest.json')}
        self.planfile=self.deliver/'transaction-plan.json';self.planfile.write_bytes(m.encoded(self.plan));self.planhash=m.sha(self.planfile)
        m.idle=lambda root:None;self.chown=patch.object(m.os,'chown',lambda *args:None,create=True);self.chown.start()
        self.tx=m.Transaction(self.planfile,self.planhash)
        self.before={p:m.stable(m.metadata(p)) for p in root.rglob('*') if p.is_file() and self.op not in p.parents}

    def tearDown(self):self.chown.stop();self.tmp.cleanup()
    def restored(self):
        for path,old in self.before.items():self.assertEqual(self.t.stable(self.t.metadata(path)),old,str(path))
        for rel in self.t.NEW_BINDINGS:self.assertFalse((self.root/rel).exists())

    def test_default_inspect_readonly(self):
        files={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(self.tx.inspect()['status'],'RF_off_plan_verified')
        self.assertEqual(files,{str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_complete_chain_and_wrong_order_refused(self):
        self.tx.install_main();self.tx.register()
        with self.assertRaises(ValueError):self.tx.rollback_main()
        self.tx.rollback_bindings();self.assertEqual(self.t.sha(self.root/self.t.MAIN),self.plan['candidate_main'])
        self.tx.rollback_main();self.restored();self.tx.rollback_main();self.restored()

    def test_main_failure_restores_exact(self):
        original=self.t.atomic;fired=[False]
        def injected(path,*args,**kw):
            if path==self.root/self.t.MAIN and not fired[0]:fired[0]=True;raise RuntimeError('main fault')
            return original(path,*args,**kw)
        self.t.atomic=injected
        with self.assertRaises(RuntimeError):self.tx.install_main()
        self.assertEqual(self.tx.state()['status'],'rolled_back_exact');self.restored()

    def test_last_binding_failure_then_main_restore(self):
        self.tx.install_main();original=self.t.atomic;fired=[False]
        def injected(path,*args,**kw):
            if path==self.root/self.t.OLD_BINDINGS[-1] and not fired[0]:fired[0]=True;raise RuntimeError('last binding fault')
            return original(path,*args,**kw)
        self.t.atomic=injected
        with self.assertRaises(RuntimeError):self.tx.register()
        self.assertEqual(self.tx.state()['status'],'bindings_restored_RF_off');self.tx.rollback_main();self.restored()

    def test_foreign_helper_prevents_both_rollbacks(self):
        self.tx.install_main();self.tx.register();path=self.root/self.t.OLD_BINDINGS[-1];path.write_bytes(b'foreign helper')
        with self.assertRaises(ValueError):self.tx.rollback_bindings()
        with self.assertRaises(ValueError):self.tx.rollback_main()
        self.assertEqual(path.read_bytes(),b'foreign helper')

    def test_foreign_source_not_overwritten(self):
        self.tx.install_main();path=self.root/self.t.SOURCE;path.write_bytes(b'foreign source')
        with self.assertRaises(ValueError):self.tx.rollback_main()
        self.assertEqual(path.read_bytes(),b'foreign source')

    def test_protected_cache_change_refuses_before_install(self):
        self.cache.write_bytes(b'foreign cache')
        with self.assertRaises(ValueError):self.tx.install_main()
        self.assertEqual(self.t.sha(self.root/self.t.MAIN),self.t.BASE_MAIN)

    def test_extra_registry_between_phases_refuses(self):
        self.tx.install_main();new=self.root/'configs/external-registry.json';new.write_bytes(b'foreign new registry')
        with self.assertRaises(ValueError):self.tx.register()
        with self.assertRaises(ValueError):self.tx.rollback_main()
        self.assertEqual(new.read_bytes(),b'foreign new registry')

    def test_existing_capture_path_refuses(self):
        path=self.root/self.t.OLD_BINDINGS[0];path.write_bytes(b'existing capture')
        with self.assertRaises(ValueError):self.tx.inspect()
        self.assertEqual(path.read_bytes(),b'existing capture')

    def test_candidate_corruption_refuses(self):
        Path(self.plan['main_files'][self.t.MAIN]['asset']).write_bytes(b'corrupt candidate')
        with self.assertRaises(ValueError):self.t.Transaction(self.planfile,self.planhash)

    def test_plan_digest_and_receipt_drift_refuse(self):
        with self.assertRaises(ValueError):self.t.Transaction(self.planfile,'0'*64)
        (self.op/'built-manifest.json').write_bytes(b'changed receipt')
        with self.assertRaises(ValueError):self.t.Transaction(self.planfile,self.planhash)

    def test_foreign_backup_never_restored(self):
        self.tx.install_main();(self.tx.backup/self.t.MAIN).write_bytes(b'bad backup')
        with self.assertRaises(ValueError):self.tx.rollback_main()
        self.assertEqual(self.t.sha(self.root/self.t.MAIN),self.plan['candidate_main'])

    def test_extra_registry_after_registration_preserved(self):
        self.tx.install_main();self.tx.register();self.foreign_registry.write_bytes(b'foreign changed registry')
        with self.assertRaises(ValueError):self.tx.rollback_bindings()
        self.assertEqual(self.foreign_registry.read_bytes(),b'foreign changed registry')

if __name__=='__main__':unittest.main(verbosity=2)
