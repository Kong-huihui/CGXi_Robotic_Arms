from pathlib import Path
import sys,unittest,json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pdcp_reordering_config import configure_pdcp_reordering as apply, read_pdcp_reordering as read, verify_ue_pdcp_reordering as verify, ue_pdcp_verification_args

def xml(ms=200,drb=1,pdcp=True,timer=True):
    p=('<pdcp-Config>'+ (f'<t-Reordering><ms{ms}/></t-Reordering>'if timer else '')+'</pdcp-Config>')if pdcp else ''
    return f'<RadioBearerConfig><drb-ToAddModList><DRB-ToAddMod><drb-Identity>{drb}</drb-Identity>{p}</DRB-ToAddMod></drb-ToAddModList></RadioBearerConfig>'

class Tests(unittest.TestCase):
    def test_default_identical(self):
        for text in ['', '# comment\n', 'not even valid input {']:
            self.assertEqual(apply(text,None),text)
        self.assertEqual(ue_pdcp_verification_args(None),[])
    def test_insert_and_replace(self):
        for text in ['', 'x=3;','pdcp={};','pdcp={drb={};};','pdcp={drb={sn_size="len18bits";};};',
                     'pdcp={drb={t_reordering="ms100";};};','pdcp : {drb : {t_reordering="infinity";};};',
                     'pdcp = {\n  drb = {\n    t_reordering = "ms100"; // note\n  };\n};\n']:
            for ms in [100,200]:
                out=apply(text,ms);self.assertEqual(read(out),ms);self.assertEqual(apply(out,ms),out)
    def test_ignore_comments_strings_nested(self):
        text='# pdcp={bad};\ns="pdcp={drb={}}";\ngNBs=({pdcp={drb={t_reordering="ms100";};};});\n/* pdcp = {} */\n'
        out=apply(text,200);self.assertTrue(out.startswith(text));self.assertEqual(read(out),200)
    def test_only_scalar_changes(self):
        before='pdcp={drb={sn_size="len18bits"; t_reordering="ms100"; discard_timer="infinity";};};'
        self.assertEqual(apply(before,200),before.replace('ms100','ms200'))
    def test_reject_ambiguous_or_invalid(self):
        for text in ['pdcp={}; pdcp={};','pdcp=3;','pdcp={drb=4;};','pdcp={drb={};drb={};};',
                     'pdcp={drb={t_reordering="ms100";t_reordering="ms200";};};',
                     'pdcp={drb={t_reordering=100;};};','pdcp={drb={t_reordering="ms201";};};',
                     'pdcp={','/* bad','x="unterminated']:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):apply(text,200)
        for ms in [0,201,'200',True]:
            with self.assertRaises(ValueError):apply('',ms)
    def test_args(self):self.assertEqual(ue_pdcp_verification_args(100),['--log_config.ASN1_debug','1'])
    def test_received_success(self):
        r=verify('[RRC]\n'+xml(),200);self.assertTrue(r['state_verified']);self.assertEqual(r['observed_ms'],200)
    def test_wrong_drb_and_arbitrary_strings(self):
        for log in [xml(drb=2),'ms200','t_reordering="ms200";', '<NAS>ms200</NAS>', '']:
            self.assertFalse(verify(log,200)['state_verified'])
    def test_latest_config(self):
        self.assertFalse(verify(xml(200)+xml(100),200)['state_verified'])
        self.assertTrue(verify(xml(100)+xml(200),200)['state_verified'])
        self.assertTrue(verify(xml(200)+xml(pdcp=False),200)['state_verified'])
        self.assertFalse(verify(xml(200)+xml(timer=False),200)['state_verified'])
    def test_malformed_incomplete_and_release(self):
        for tail in ['<RadioBearerConfig>','<RadioBearerConfig>BAD & XML</RadioBearerConfig>',
                     '<RadioBearerConfig><drb-ToReleaseList><DRB-Identity>1</DRB-Identity></drb-ToReleaseList></RadioBearerConfig>']:
            self.assertFalse(verify(xml()+tail,200)['state_verified'])
    def test_no_secret_output(self):
        r=verify('AUTH_SECRET NAS_PAYLOAD'+xml(),200)
        self.assertNotIn('SECRET',json.dumps(r));self.assertNotIn('NAS',json.dumps(r))
    def test_real_config_transform(self):
        p=Path(__file__).resolve().parents[1]/'private_snapshots/bearer_audit/gnb-config.conf'
        text=p.read_text(encoding='utf-8');self.assertIsNone(read(text))
        out=apply(text,200);self.assertTrue(out.startswith(text));self.assertEqual(read(out),200)
        # Original live input file is never written by this test.

if __name__=='__main__':unittest.main()
