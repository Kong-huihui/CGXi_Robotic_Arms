"""Real sealed helper rebindings plus synthetic build-receipt boundary checks."""
from pathlib import Path
import copy, json, tempfile, unittest
import prepare_delivery as p
import transaction as t

class Prepare(unittest.TestCase):
    def setUp(self):
        self.before={
            'scripts/ue_prach_linear_amp.py':(p.HERE.parent/'fo_continuous/ue_prach_linear_amp_candidate.py').read_bytes(),
            'scripts/ue_fo_phase_continuous.py':(p.WORKSPACE/'ue_fo_phase_continuous.py').read_bytes()}
        pc=p.constants(self.before['scripts/ue_prach_linear_amp.py'])['EXPECTED_FILES']
        fc=p.constants(self.before['scripts/ue_fo_phase_continuous.py'])['EXPECTED_FILES']
        for i,(rel,mode) in enumerate(zip(t.OLD_BINDINGS[:3],p.MODES)):
            files=[{k:v for k,v in fc.items() if k in (t.MAIN,'ran/executables/nr-ue.c','ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c','ran/openair1/PHY/NR_UE_TRANSPORT/oai_sync_private_iq.h')},pc,fc][i]
            data={'schema':1,'mode':mode,'files':{str(p.R/k):v for k,v in files.items()},'unmodified_proof':'preserve exact fields'}
            if i==2:data['prach_helper_sha256']=p.PRACH_SHA
            self.before[rel]=t.encoded(data)
        self.new='a'*64
        op=p.R/'private/ue-fo-llr-fixture'
        self.build={'status':'isolated_built_not_installed','operation':str(op),'active_main':t.FO_MAIN,'baseline_link_sha256':t.FO_MAIN,
                    'protected_unchanged':True,'production_changes':False,'RF_started':False,'candidate_main_sha256':self.new,
                    'source_before_sha256':t.SOURCE_OLD,'source_candidate_sha256':t.SOURCE_NEW,'header_sha256':t.HEADER_NEW,
                    'decoder_library_sha256':'1d44cd37714273e53a18428654c776df945536c8ccf40e6f91f1656223a53af5',
                    'full_ninja_executed':False,'default_capture_enabled':False,'changed_archive_members':['nr_dlsch_decoding.c.o'],
                    'archive_members':{**{'member'+str(i):{'before':'same','after':'same'} for i in range(42)},'nr_dlsch_decoding.c.o':{'before':'old','after':'new'}},
                    'link_overrides':{str(op/'stage/nr-ue.c.o'):'5b2bc88b7b807d01ebfadeae7777a94eea602c3661ef841d87bf1ee50f6c492d',
                                      str(op/'stage/libnr_phy_common.a'):'eb4511b81c358aeb0931fa6c39b9e07d4345a1140570e40a5a6d71c2a2619164'}}

    def test_real_helpers_exact_minimal_changes(self):
        new,preserved=p.rebind(self.before,self.new)
        pc=p.constants(new['scripts/ue_prach_linear_amp.py']);fc=p.constants(new['scripts/ue_fo_phase_continuous.py'])
        self.assertEqual(pc['EXPECTED_FILES'][t.MAIN],self.new);self.assertEqual(fc['EXPECTED_FILES'][t.MAIN],self.new)
        self.assertEqual(fc['PRACH_HELPER_SHA256'],t.digest(new['scripts/ue_prach_linear_amp.py']))
        for rel in t.OLD_BINDINGS[:3]:
            obj=json.loads(new[rel]);obj['files'][str(p.R/t.MAIN)]=t.FO_MAIN
            if rel==t.OLD_BINDINGS[2]:obj['prach_helper_sha256']=p.PRACH_SHA
            self.assertEqual(obj,json.loads(self.before[rel]))
        self.assertEqual(len(preserved),7)

    def test_changed_helper_refuses(self):
        for rel in t.OLD_BINDINGS[3:]:
            with self.subTest(rel=rel):
                old=dict(self.before);old[rel]+=b'\n# foreign change\n'
                with self.assertRaises(ValueError):p.rebind(old,self.new)

    def test_old_or_partial_registry_refuses(self):
        for rel in t.OLD_BINDINGS[:3]:
            for edit in ('oldmain','missingfile','mode'):
                with self.subTest(rel=rel,edit=edit):
                    old=dict(self.before);o=json.loads(old[rel])
                    if edit=='oldmain':o['files'][str(p.R/t.MAIN)]='465b'+'0'*60
                    if edit=='missingfile':del o['files'][str(p.R/t.MAIN)]
                    if edit=='mode':o['mode']='foreign'
                    old[rel]=t.encoded(o)
                    with self.assertRaises(ValueError):p.rebind(old,self.new)

    def test_build_guard_matrix(self):
        self.assertEqual(p.validate_receipt(self.build),p.R/'private/ue-fo-llr-fixture')
        for key,bad in [('active_main','465b'+'0'*60),('protected_unchanged',False),('production_changes',True),('RF_started',True),
                        ('candidate_main_sha256',t.FO_MAIN),('candidate_main_sha256','unknown'),('full_ninja_executed',True),
                        ('default_capture_enabled',True),('header_sha256','0'*64),('changed_archive_members',['foreign.o'])]:
            with self.subTest(key=key,bad=bad):
                b=copy.deepcopy(self.build);b[key]=bad
                with self.assertRaises(ValueError):p.validate_receipt(b)

    def test_foreign_archive_member_refuses(self):
        b=copy.deepcopy(self.build);b['archive_members']['member3']['after']='changed'
        with self.assertRaises(ValueError):p.validate_receipt(b)

    def test_preserved_resync_or_fo_object_refuses(self):
        for key in self.build['link_overrides']:
            b=copy.deepcopy(self.build);b['link_overrides'][key]='0'*64
            with self.assertRaises(ValueError):p.validate_receipt(b)

    def test_complete_local_seal_binds_all_helpers(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);before=base/'before';receipt=base/'build.json';receipt.write_bytes(t.encoded(self.build))
            for rel,raw in self.before.items():path=before/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
            out=base/'out';delivery=p.seal(receipt,before,out);plan=json.loads((out/'transaction-plan.json').read_bytes())
            self.assertEqual(plan['candidate_main'],self.new);self.assertEqual(set(plan['bindings']),set(t.OLD_BINDINGS+t.NEW_BINDINGS))
            self.assertEqual(delivery['plan_sha256'],p.sha(out/'transaction-plan.json'))
            registry=json.loads((out/'assets/configs/private-llr-registry.json').read_bytes())
            self.assertEqual(len(registry['files']),5);self.assertEqual(registry['files'][str(p.R/t.MAIN)],self.new)
            self.assertNotIn('\\',next(iter(registry['files'])))
            with self.assertRaises(ValueError):p.seal(receipt,before,out)

if __name__=='__main__':unittest.main(verbosity=2)
