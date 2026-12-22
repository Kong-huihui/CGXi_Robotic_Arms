import unittest
from analyze_ul_outcome import parse,INIT
def sample(kind,call,f,s,rb,n):
    return f'OAI_UL_OUTCOME_SAMPLE kind={kind} call={call} f={f} s={s} rnti=1 pid=2 round=0 pass={int(kind=="success_phase")} dtx=0 cqi=180 rssi=900 mcs=0 rb_start={rb} rb_size={n} tbs_bytes=384 start=0 len=13 dmrs=2049 k2=6 tda=0 grant_f={f} grant_s={s}\n'
def fixture():
    return INIT+'\n'+''.join([
      'OAI_UL_OUTCOME_FINAL schema=1 calls=5002 invalid=0 warmup_calls=5000 failures_saved=1 successes_saved=1 scope=shutdown_snapshot\n',
      'OAI_UL_OUTCOME_BUCKET window=all parity=0 slot=7 round=0 ok=5001 fail=0 dtx=0\n',
      'OAI_UL_OUTCOME_BUCKET window=all parity=1 slot=19 round=0 ok=0 fail=1 dtx=0\n',
      'OAI_UL_OUTCOME_BUCKET window=after5000 parity=0 slot=7 round=0 ok=1 fail=0 dtx=0\n',
      'OAI_UL_OUTCOME_BUCKET window=after5000 parity=1 slot=19 round=0 ok=0 fail=1 dtx=0\n',
      sample('fail',5001,1,19,139,134),sample('success_phase',5002,2,7,0,135)])
class Parser(unittest.TestCase):
    def test_valid(self):
        r=parse(fixture());self.assertTrue(r['bucket_total_matches_final']);self.assertEqual(r['hypothesis']['bounded_failure_samples_matching'],1)
    def test_incomplete_reject(self):
        for bad in (fixture().rstrip('\n'),fixture().replace(INIT+'\n',''),fixture().replace('OAI_UL_OUTCOME_FINAL','OAI_UL_OUTCOME_BROKEN')):
            with self.assertRaises(ValueError):parse(bad)
    def test_duplicate_reject(self):
        with self.assertRaises(ValueError):parse(fixture()+INIT+'\n')
        with self.assertRaises(ValueError):parse(fixture()+fixture().splitlines(keepends=True)[2])
    def test_bounds_reject(self):
        for old,new in [('slot=7','slot=20'),('dtx=0','dtx=99'),('failures_saved=1','failures_saved=2')]:
            with self.assertRaises(ValueError):parse(fixture().replace(old,new))
    def test_snapshot_overlap_explicit(self):
        r=parse(fixture().replace('calls=5002','calls=5003'));self.assertFalse(r['bucket_total_matches_final']);self.assertEqual(r['snapshot_discrepancy'],-1)
    def test_grant_mismatch_kept(self):
        r=parse(fixture().replace('grant_s=19','grant_s=18'));self.assertEqual(len(r['sample_scheduled_receive_identity_mismatches']),1)
if __name__=='__main__':unittest.main()
