"""Local fixture/fault tests. Never connects, starts RF, or edits recorded evidence."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import run_communication_profile as profile
import continuity_monitor as monitor


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.case='fixture180';self.seconds=600;self.start=1800000000.2
        self.control=self.root/(self.case+'-control');self.control.mkdir()
        self.measurement=self.root/(self.case+'-tcp');self.measurement.mkdir()
        self.sha=hashlib.sha256((ROOT/'continuity_monitor.py').read_bytes()).hexdigest()
        self.args=SimpleNamespace(case=self.case,seconds=600,direction='dl',congestion='bbr',recovery_cycles=0)
        self.result={'name':self.case+'-tcp','started_unix':self.start,'requested_seconds':600,
                     'direction':'dl','congestion':'bbr','streams':1,'protocol':'TCP','full_window':True,
                     'error':None,'receiver_mbps':112.3,'receiver':{'start':0,'end':600.001,'seconds':600.001},
                     'transport_before':{'radio_threads':{}},'transport_after':{'radio_threads':{}}}
        self.outcome={'case':self.case,'measurement':'completed','cleanup':'owned_supervisors_exited',
                      'upf_buffer':'restored_original_getter','continuity_monitors':{'gnb':self.case,'ue':self.case},
                      'pre_rf_clock_calibration':{}}
        self.summaries={}
        for index,(role,offset,user) in enumerate([('gnb',-.57,'yuzhuo'),('ue',151.7,'kong')]):
            calibration={'host_ahead_seconds':offset,'round_trip_seconds':.02,'local_midpoint_unix':self.start-30}
            self.outcome['pre_rf_clock_calibration'][role]={'selected':calibration,'samples':[calibration]}
            exe='/home/'+user+'/fix_oran/hardware_migration_20261113/ran/build-dpdkrf/'+('nr-softmodem' if role=='gnb' else 'nr-uesoftmodem')
            base={'role':role,'case':self.case,'pid':100+index,'process_start_ticks':12000+index,
                  'exe':exe,'exe_sha256':str(index+1)*64,'boot_id':('a' if index==0 else 'b')*8+'-aaaa-bbbb-cccc-123456789abc'}
            for when,wall,mono in [('transport_before',self.start-1,10000),('transport_after',self.start+601.2,10602.2)]:
                self.result[when]['radio_threads'][role]={**base,'sample_wall_ns':int((wall+offset)*1e9),'sample_mono_ns':int(mono*1e9)}
            first=self.start-10+offset;last=first+615
            self.summaries[role]={'schema_version':2,'role':role,'case':self.case,'pid':base['pid'],
                'start_ticks':base['process_start_ticks'],'exe':exe,'exe_sha256':base['exe_sha256'],'boot_id':base['boot_id'],
                'cwd':'/home/'+user+'/fix_oran/hardware_migration_20261113/private/'+self.case,
                'helper_sha256':self.sha,'identity_errors':[],'ended_reason':'radio_exited','period_seconds':5,
                'requested_seconds':690,'samples':124,'max_sample_gap_seconds':5.000001,'max_wall_clock_step_seconds':.000001,
                'started_unix':first-.01,'ended_unix':last+5,'elapsed_seconds':620.01,
                'first':{'unix':first,'elapsed':.01},'last':{'unix':last,'elapsed':615.01}}
        self.client={'start':{'timestamp':{'timesecs':1800000151},'test_start':{
            'protocol':'TCP','duration':600,'num_streams':1,'omit':0,'reverse':1}}}
        self.save()

    def tearDown(self):self.temp.cleanup()

    def save(self):
        for role,summary in self.summaries.items():
            (self.control/(role+'-continuity-memory.json')).write_text(json.dumps(summary),encoding='utf-8')
        (self.measurement/'client.json').write_text(json.dumps(self.client),encoding='utf-8')

    def check(self):
        self.save()
        return profile.validate_continuity(self.result,self.outcome,self.control,self.measurement,
                                           self.case,self.seconds,self.args.recovery_cycles,self.sha)

    def test_good_long_window(self):
        self.assertTrue(self.check()['passed'])
        result=profile.evaluate_acceptance(self.result,self.outcome,self.args,self.root)
        self.assertTrue(result['acceptance_passed']);self.assertEqual(result['receiver_mbps'],112.3)

    def test_monitor_failures_reject_without_losing_throughput(self):
        faults=[('missing_boot',lambda s:s.pop('boot_id')),
                ('changed_boot',lambda s:s.update(boot_id='c'*8+'-aaaa-bbbb-cccc-123456789abc')),
                ('pid_reuse',lambda s:s.update(start_ticks=s['start_ticks']+1)),
                ('pid_change',lambda s:s.update(pid=s['pid']+10)),
                ('exe_hash',lambda s:s.update(exe_sha256='e'*64)),
                ('exe_path',lambda s:s.update(exe='/tmp/not-owned')),
                ('cwd',lambda s:s.update(cwd='/tmp/fixture180')),
                ('helper_hash',lambda s:s.update(helper_sha256='f'*64)),
                ('old_schema',lambda s:s.update(schema_version=1)),
                ('wrong_case',lambda s:s.update(case='old')),
                ('wrong_role',lambda s:s.update(role='gnb')),
                ('identity_error',lambda s:s.update(identity_errors=['changed'])),
                ('bad_end',lambda s:s.update(ended_reason='identity_error')),
                ('bad_period',lambda s:s.update(period_seconds=10)),
                ('bad_bound',lambda s:s.update(requested_seconds=600)),
                ('few_samples',lambda s:s.update(samples=1)),
                ('gap',lambda s:s.update(max_sample_gap_seconds=10.0001)),
                ('nan_gap',lambda s:s.update(max_sample_gap_seconds=float('nan'))),
                ('missing_gap',lambda s:s.pop('max_sample_gap_seconds')),
                ('clock_step',lambda s:s.update(max_wall_clock_step_seconds=5.1)),
                ('bad_count',lambda s:s.update(samples=900)),
                ('truncated_count',lambda s:s.update(samples=10)),
                ('early_stop',lambda s:(s.update(samples=110),s['last'].update(unix=s['first']['unix']+545,elapsed=545.01))),
                ('late_start',lambda s:(s.update(samples=120),s['first'].update(unix=s['first']['unix']+20,elapsed=20.01)))]
        original=copy.deepcopy(self.summaries['ue'])
        for name,mutate in faults:
            with self.subTest(name=name):
                self.summaries['ue']=copy.deepcopy(original);mutate(self.summaries['ue'])
                self.assertFalse(self.check()['passed'])
                evaluated=profile.evaluate_acceptance(self.result,self.outcome,self.args,self.root)
                self.assertFalse(evaluated['acceptance_passed'])
                self.assertTrue(evaluated['dl_over_100mbps']);self.assertEqual(evaluated['receiver_mbps'],112.3)

    def test_missing_and_invalid_summary(self):
        path=self.control/'gnb-continuity-memory.json'
        for content in (None,'{bad','null','[]'):
            with self.subTest(content=content):
                if content is None:path.unlink(missing_ok=True)
                else:path.write_text(content,encoding='utf-8')
                self.assertFalse(profile.validate_continuity(self.result,self.outcome,self.control,self.measurement,
                                                            self.case,600,helper_sha=self.sha)['passed'])

    def test_snapshot_and_case_faults(self):
        baseline=copy.deepcopy(self.result)
        for key,value in [('pid',999),('process_start_ticks',999),('exe_sha256','0'*64),
                          ('boot_id','0'*8+'-aaaa-bbbb-cccc-123456789abc'),('case','old'),('exe','/tmp/wrong'),
                          ('sample_wall_ns',0),('sample_mono_ns',0)]:
            with self.subTest(key=key):
                self.result=copy.deepcopy(baseline);self.result['transport_after']['radio_threads']['ue'][key]=value
                self.assertFalse(self.check()['passed'])
        self.result=baseline;self.outcome['continuity_monitors']['gnb']='other'
        self.assertFalse(self.check()['passed'])

    def test_clock_and_client_faults(self):
        original=copy.deepcopy(self.outcome)
        for key,value in [('host_ahead_seconds',0),('round_trip_seconds',2),('local_midpoint_unix',self.start+1)]:
            with self.subTest(key=key):
                self.outcome=copy.deepcopy(original)
                self.outcome['pre_rf_clock_calibration']['ue']['selected'][key]=value
                self.assertFalse(self.check()['passed'])
        self.outcome=original
        for key,value in [('protocol','UDP'),('duration',601),('num_streams',2),('omit',10),('reverse',0)]:
            old=copy.deepcopy(self.client)
            with self.subTest(key=key):
                self.client['start']['test_start'][key]=value
                self.assertFalse(self.check()['passed'])
            self.client=old

    def test_recovery_final_gnb_case(self):
        self.args.recovery_cycles=3;new=self.case+'-g3'
        self.outcome['continuity_monitors']['gnb']=new
        for when in ('transport_before','transport_after'):self.result[when]['radio_threads']['gnb']['case']=new
        self.summaries['gnb']['case']=new;self.summaries['gnb']['cwd']+='-g3'
        self.assertTrue(self.check()['passed'])

    def test_short_window_does_not_claim_continuity(self):
        result=profile.validate_continuity({}, {}, self.control,self.measurement,self.case,599)
        self.assertFalse(result['required']);self.assertIsNone(result['passed'])

    def test_gap_and_endpoint_boundaries(self):
        self.summaries['ue']['max_sample_gap_seconds']=10
        self.assertTrue(self.check()['passed'])
        self.summaries['ue']['max_sample_gap_seconds']=10.000001
        self.assertFalse(self.check()['passed'])
        self.summaries['ue']['max_sample_gap_seconds']=5.000001
        original=copy.deepcopy(self.summaries['ue'])
        # Move the whole monitoring span, retaining valid sample timing. Late
        # first observation is rejected when beyond the explicit endpoint slack.
        for shift,passed in [(10,True),(20,False)]:
            self.summaries['ue']=copy.deepcopy(original)
            for key in ('started_unix','ended_unix'):self.summaries['ue'][key]+=shift
            for key in ('first','last'):self.summaries['ue'][key]['unix']+=shift
            self.assertEqual(self.check()['passed'],passed)

    def test_acceptance_failure_writes_summary_without_changing_result(self):
        original_root=profile.ROOT
        # Simulate a completed subprocess without ever invoking an RF launcher.
        def completed(command,cwd):
            control=cwd/'evidence'/(self.case+'-control');control.mkdir(parents=True)
            measure=cwd/'evidence'/(self.case+'-tcp');measure.mkdir()
            (control/'outcome.json').write_text(json.dumps(self.outcome),encoding='utf-8')
            (measure/'result.json').write_text(json.dumps(self.result),encoding='utf-8')
            (measure/'client.json').write_text(json.dumps(self.client),encoding='utf-8')
            return SimpleNamespace(returncode=0)
        staging=self.root/'fake-workspace';staging.mkdir()
        (staging/'continuity_monitor.py').write_bytes((ROOT/'continuity_monitor.py').read_bytes())
        with mock.patch.object(profile,'ROOT',staging),mock.patch.object(profile.subprocess,'run',side_effect=completed),mock.patch('builtins.print'):
            self.assertEqual(profile.main([self.case,'--seconds','600']),2)
        acceptance=json.loads((staging/'evidence'/(self.case+'-control')/'profile-acceptance.json').read_text(encoding='utf-8'))
        preserved=json.loads((staging/'evidence'/(self.case+'-tcp')/'result.json').read_text(encoding='utf-8'))
        self.assertFalse(acceptance['acceptance_passed']);self.assertEqual(preserved,self.result)

    def test_monitor_gap_aggregation(self):
        report={'samples':0,'max_sample_gap_seconds':0,'max_wall_clock_step_seconds':0}
        for elapsed,wall in [(0,100),(5.2,105.2),(12,112.1)]:
            monitor.record_sample(report,{'elapsed':elapsed,'unix':wall,'VmRSS':1000})
        self.assertEqual(report['samples'],3);self.assertAlmostEqual(report['max_sample_gap_seconds'],6.8)
        self.assertAlmostEqual(report['max_wall_clock_step_seconds'],.1)
        with self.assertRaises(AssertionError):monitor.record_sample(report,{'elapsed':12,'unix':113})

    def test_two_rf_plans_dry_run_only(self):
        for name in profile.NAMES:
            with self.subTest(plan=name),mock.patch.object(profile.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run:
                self.assertEqual(profile.main(['dryfixture','--rf-plan',name,'--seconds','600','--dry-run']),0)
                command=run.call_args.args[0]
                self.assertEqual(command[command.index('--rf-plan')+1],name)
                self.assertIn('--dry-run',command)

    def test_historical_long170_not_retroactively_certified(self):
        result=profile.load_json(ROOT/'evidence/long170-tcp/result.json')
        outcome=profile.load_json(ROOT/'evidence/long170-control/outcome.json')
        args=SimpleNamespace(case='long170',seconds=1200,direction='dl',congestion='bbr',recovery_cycles=0)
        checked=profile.evaluate_acceptance(result,outcome,args,ROOT/'evidence')
        self.assertTrue(checked['dl_over_100mbps']);self.assertFalse(checked['continuity']['passed'])
        self.assertFalse(checked['acceptance_passed']);self.assertGreater(checked['receiver_mbps'],100)


if __name__=='__main__':unittest.main(verbosity=2)
