import importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
SCRIPT=Path(__file__).with_name('install_candidate.py')
class Transaction(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.base=Path(self.tmp.name)
        spec=importlib.util.spec_from_file_location('ulinstall',SCRIPT);self.m=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.m);m=self.m
        m.R=self.base/'root';m.R.mkdir();m.A=self.base/'assets';m.A.mkdir();m.OP=m.R/'private/op';(m.OP/'stage').mkdir(parents=True)
        m.OLD_STAGE=m.R/'candidates/rlc-poll-highest-v2-initial';m.OLD_STAGE.mkdir(parents=True);m.NEW_STAGE=m.R/'candidates/rlc-poll-highest-v2-ul-outcome01'
        ps=m.paths()
        for p in ps.values():p.parent.mkdir(parents=True,exist_ok=True)
        m.NEW_STAGE.rmdir()
        for k in ('main','source','helper'):ps[k].write_bytes(('old-'+k).encode())
        for k,filename in [('main','nr-softmodem'),('source','gNB_scheduler_ulsch.c'),('header','oai_ul_outcome_diag.h')]: (m.OP/'stage'/filename).write_bytes(('new-'+k).encode())
        (m.A/'verify_gnb_rx_burst.py').write_bytes(b'new-helper')
        m.OLD_MAIN=m.sha(ps['main']);m.SOURCE_OLD=m.sha(ps['source']);m.HELPER_OLD=m.sha(ps['helper'])
        m.NEW_MAIN=m.sha(m.OP/'stage/nr-softmodem');m.SOURCE_NEW=m.sha(m.OP/'stage/gNB_scheduler_ulsch.c');m.HEADER_NEW=m.sha(m.OP/'stage/oai_ul_outcome_diag.h');m.HELPER_NEW=m.sha(m.A/'verify_gnb_rx_burst.py')
        rlc=m.R/'ran/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c';rlc.parent.mkdir(parents=True);rlc.write_bytes(b'rlc');m.RLC_SOURCE=m.sha(rlc)
        (m.OLD_STAGE/'state.json').write_text(json.dumps({'phase':'complete','main_sha256':m.OLD_MAIN,'source_sha256':m.RLC_SOURCE}));m.OLD_STAGE_SHA=m.sha(m.OLD_STAGE/'state.json')
        (m.OP/'built-manifest.json').write_text(json.dumps({'status':'isolated_built_not_installed','protected_unchanged':True,'baseline_link_sha256':m.OLD_MAIN,'main_sha256':m.NEW_MAIN,'changed_archive_members':['gNB_scheduler_ulsch.c.o'],'unchanged_archive_members':64,'protected':{}}))
        m.BUILT_SHA=m.sha(m.OP/'built-manifest.json')
        m.no_rf=lambda:None
        self.chown=patch.object(m.os,'chown',lambda *a:None,create=True);self.chown.start()
        # Windows cannot represent POSIX 0600/0644. Emulate only that metadata
        # field; byte replacement, timestamps, rollback and foreign guards are real.
        mode_map={};real_snapshot=m.snapshot;real_atomic=m.atomic
        def snapshot(p):
            result=real_snapshot(p)
            if result is not None and str(p) in mode_map:result['mode']=mode_map[str(p)]
            return result
        def atomic(src,dst,meta):
            real_atomic(src,dst,meta);mode_map[str(dst)]=meta['mode']
        m.snapshot=snapshot;m.atomic=atomic
        self.before={k:m.snapshot(p) for k,p in ps.items()}
    def tearDown(self):self.chown.stop();self.tmp.cleanup()
    def test_inspect_readonly(self):
        self.m.inspect();self.assertEqual(self.before,{k:self.m.snapshot(p) for k,p in self.m.paths().items()})
    def test_install_and_binding_first_rollback(self):
        m=self.m;r=m.install();self.assertEqual(r['status'],'installed_default_off_RF_off');m.restore(r)
        self.assertEqual(r['rollback_order'][:3],['stage','helper','main']);self.assertEqual(self.before,{k:m.snapshot(p) for k,p in m.paths().items()})
    def test_each_replace_failure_rolls_back(self):
        # One injected error after the main replacement; restoration must restore prior mutations exactly.
        m=self.m;original=m.atomic;count=[0]
        def faulty(*args):
            count[0]+=1
            if count[0]==4:raise RuntimeError('injected helper replacement failure')
            return original(*args)
        m.atomic=faulty
        with self.assertRaises(RuntimeError):m.install()
        self.assertEqual(self.before,{k:m.snapshot(p) for k,p in m.paths().items()})
    def test_foreign_main_refuses_all_rollback(self):
        m=self.m;r=m.install();m.paths()['main'].write_bytes(b'foreign')
        state=m.snapshot(m.paths()['stage']);helper=m.snapshot(m.paths()['helper'])
        with self.assertRaises(AssertionError):m.restore(r)
        self.assertEqual(state,m.snapshot(m.paths()['stage']));self.assertEqual(helper,m.snapshot(m.paths()['helper']))
    def test_corrupt_backup_refuses(self):
        m=self.m;r=m.install();(m.OP/'before-install/main').write_bytes(b'bad')
        with self.assertRaises(AssertionError):m.restore(r)
        self.assertEqual(m.sha(m.paths()['main']),m.NEW_MAIN)
    def test_existing_header_refuses(self):
        m=self.m;m.paths()['header'].write_bytes(b'foreign')
        with self.assertRaises(AssertionError):m.inspect()
    def test_existing_stage_refuses(self):
        m=self.m;m.NEW_STAGE.mkdir()
        with self.assertRaises(AssertionError):m.inspect()
    def test_old_stage_change_refuses(self):
        m=self.m;(m.OLD_STAGE/'state.json').write_bytes(b'foreign')
        with self.assertRaises(AssertionError):m.inspect()
    def test_foreign_stage_file_refuses_all_rollback(self):
        m=self.m;r=m.install();(m.NEW_STAGE/'foreign').write_bytes(b'keep')
        with self.assertRaises(AssertionError):m.restore(r)
        self.assertEqual(m.sha(m.paths()['main']),m.NEW_MAIN);self.assertEqual(m.sha(m.paths()['helper']),m.HELPER_NEW)
if __name__=='__main__':unittest.main()
