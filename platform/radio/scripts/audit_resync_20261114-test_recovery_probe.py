"""Fault tests for recovery acceptance. No network or RF is used."""
import contextlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recovery_probe as r


class RecoveryAcceptance(unittest.TestCase):
    def exercise(self, fault=None, cycles=1):
        calls=[]
        phase = 'initial'
        emitted = False
        def remote(run, role, body, values, timeout=20):
            nonlocal phase, emitted
            calls.append((role,body,dict(values)))
            if body==r.STATE:
                n=sum(b==r.STATE for _,b,_ in calls)
                if fault=='identity' and n>2:
                    raise AssertionError('UE identity changed')
                raw=b'fixture status\n'
                if role=='ue' and not emitted and phase=='off':
                    raw=b'[NR_PHY] Starting re-sync detection for target Nid_cell 0\n'
                    emitted=True
                elif role=='ue' and not emitted and phase=='restarted':
                    raw=(b'' if fault=='no_sync' else b'[PHY] Got synch: hw_slot_offset 36, carrier off -422 Hz\n')
                    raw+=b'[PHY] Resynchronizing RX by 1101472 samples\n'
                    raw+=b'[NR_RRC] [UE 0] Recived RRCSetup in response to RRCReestablishment request\n'
                    emitted=True
                start=values.get('offset',0)
                parsed=r.parse_recovery_events(raw,start)
                return {'identity':{'pid':42,'start_ticks':5,'log_identity':[1,2]},
                        'log_offset':parsed['parsed_to_byte'],'log_from_offset':start,
                        'log_complete':True,**parsed}
            if body==r.STOP:
                phase='off';emitted=False
                return {'supervisor_argv':['python3','radio_session.py','gnb',values['case'],
                                          '--gnb-rlc-poll-stage','fixture','--pdcp-reordering-ms','100']}
            if body==r.PDCP_EPOCH:
                return {'state_verified':fault!='no_fresh_pdcp'}
            if body==r.SECURITY_EPOCH:
                return {'state_verified':fault!='no_fresh_security'}
            if body==r.START:
                if fault=='launch': raise RuntimeError('launch failed')
                phase='restarted';emitted=False
                return {'launch_unix':100}
            raise AssertionError('Unexpected remote operation')
        probes=0
        def probe(run):
            nonlocal probes
            probes+=1
            received=0 if probes%3==2 else 2
            if fault=='no_outage':received=2
            return {'received':received}
        def invoke(script,args):
            p=Path('evidence')/args[0];p.mkdir(parents=True)
            (p/'result.json').write_text(json.dumps({'full_window':fault!='short_measurement',
                'error':None,'receiver_mbps':105}),encoding='utf-8')
        def run(role, command, timeout):
            return {'exit':0,'stdout':json.dumps({'state_verified':fault!='bad_control'})}
        extra=[];outcome={}
        clock=0
        def monotonic():
            nonlocal clock
            clock+=11
            return clock
        with tempfile.TemporaryDirectory() as directory:
            old=os.getcwd();os.chdir(directory)
            try:
                with contextlib.ExitStack() as stack:
                    for name,value in [('remote',remote),('probe',probe)]:stack.enter_context(patch.object(r,name,value))
                    stack.enter_context(patch.object(r.time,'monotonic',monotonic))
                    stack.enter_context(patch.object(r.time,'sleep',lambda seconds:None))
                    try:
                        result=r.run_cycles(run,invoke,'fixture',cycles,10,['rlc6','uerxnormal'],extra,outcome)
                    except BaseException as error:
                        result=error
                report=json.loads(Path('evidence/fixture-recovery/result.json').read_text())
                return result,report,extra,outcome,calls
            finally:os.chdir(old)

    def test_three_separate_cycles_with_unchanged_ue(self):
        result,report,extra,outcome,calls=self.exercise(cycles=3)
        self.assertEqual(result,'fixture-g3')
        self.assertTrue(report['passed'])
        self.assertEqual(outcome['recovery']['completed_cycles'],3)
        self.assertEqual(extra,['fixture-g1','fixture-g2','fixture-g3'])
        identities=[v['identity'] for _,b,v in calls if b==r.STATE and 'identity' in v]
        self.assertTrue(all(x=={'pid':42,'start_ticks':5,'log_identity':[1,2]} for x in identities))

    def test_each_fault_is_retained_and_never_passes(self):
        for fault in ('identity','no_sync','launch','no_outage','short_measurement','bad_control','no_fresh_pdcp','no_fresh_security'):
            with self.subTest(fault=fault):
                result,report,extra,outcome,calls=self.exercise(fault)
                self.assertIsInstance(result,Exception)
                self.assertFalse(report['passed'])
                self.assertIn('failure',report)
                self.assertFalse(outcome['recovery']['passed'])
                if fault=='launch':self.assertEqual(extra,['fixture-g1'])


if __name__=='__main__':unittest.main()
