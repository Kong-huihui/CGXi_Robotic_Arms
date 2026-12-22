"""Offline rejection checks for UL50 reporting and native TDD recovery config."""
from pathlib import Path
import contextlib
import copy
import hashlib
import io
import json
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import run_robot_uplink as delivery
import recovery_probe
from nr_tdd_profile import binding


class DeliveryTests(unittest.TestCase):
    def test_target_rejects_pacing_short_missing_coverage_outage_and_low_window(self):
        result = {'direction':'ul', 'protocol':'TCP', 'full_window':True,
                  'requested_seconds':900, 'receiver_mbps':55}
        windows = {'all_received_bytes_accounted':True, 'zero_byte_intervals':0,
                   'minimum_rolling_60_interval_window':{'seconds':60, 'receiver_mbps':51}}
        continuity = {'required':True, 'passed':True}
        events = dict.fromkeys(('t310_expired', 'idle_transition', 'resync_detection',
                               'rx_alignment', 'rrc_setup_fallback', 'assertion'), 0)
        self.assertTrue(delivery.stable_target(result, windows, continuity, True, events))
        faults = [('result', 'application_paced_tcp_mbps', 55), ('result', 'requested_seconds', 60),
                  ('result', 'receiver_mbps', 49), ('result', 'direction', 'dl'),
                  ('windows', 'all_received_bytes_accounted', False), ('windows', 'zero_byte_intervals', 1),
                  ('windows', 'minimum_rolling_60_interval_window', {'seconds':60, 'receiver_mbps':49}),
                  ('continuity', 'passed', False), ('events', 'resync_detection', 1),
                  ('events', 'assertion', None)]
        for group, key, value in faults:
            args = copy.deepcopy(dict(result=result, windows=windows, continuity=continuity, events=events))
            args[group][key] = value
            with self.subTest(group=group, key=key):
                self.assertFalse(delivery.stable_target(**args, gates=True))
        self.assertFalse(delivery.stable_target(result, windows, continuity, False, events))

    def test_old_main_and_changed_estimator_are_not_selected_profile(self):
        self.assertFalse(delivery.selected_manifest('ulcce4_271_20261119')['verified'])
        self.assertFalse(delivery.selected_manifest('ulchest135_279_20261119')['verified'])
        self.assertTrue(delivery.selected_manifest('ulfixlong282_20261119')['verified'])
        self.assertFalse(delivery.selected_manifest('ulsplitlong288_20261119')['verified'])

    def test_split_revision_changes_only_two_declared_host_fields(self):
        base = json.loads((delivery.PROFILE.parent/'profile_before_split/selected-manifest-fields.json').read_bytes())
        self.assertEqual(base, json.loads((delivery.PROFILE.parent/'selected-manifest-fields.json').read_bytes()))
        base['gnb']['experiment_options']['gnb_tpool_split'] = True
        cmd = base['gnb']['command']
        cmd[cmd.index('--thread-pool')+1] = '14,3'
        self.assertEqual(base, json.loads((delivery.PROFILE.parent/'profile_rejected_split/selected-manifest-fields.json').read_bytes()))

    def test_special_slot_recovery_validates_profile_values(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); work = root/'private'/'fixture'; work.mkdir(parents=True)
            for name in ('dl5ul4', 'dl3ul6s10'):
                profile = binding(name)
                cfg = work/'run.conf'
                fields = {'dl_UL_TransmissionPeriodicity':6, 'nrofDownlinkSlots':profile['downlink_slots'],
                    'nrofUplinkSlots':profile['uplink_slots'], 'nrofDownlinkSymbols':profile['special_downlink_symbols'],
                    'nrofUplinkSymbols':profile['special_uplink_symbols']}
                def write(values):
                    cfg.write_text('\n'.join(f'{k} = {v};' for k,v in values.items()))
                    manifest = {'tdd_profile':profile, 'command':['binary', '-O', str(cfg)],
                                'files':{str(cfg):hashlib.sha256(cfg.read_bytes()).hexdigest()}}
                    (work/'manifest.json').write_text(json.dumps(manifest))
                def check():
                    with contextlib.redirect_stdout(io.StringIO()):
                        exec(recovery_probe.GNB_TDD_AFTER_RESTART,
                             {'v':{'root':str(root), 'case':'fixture', 'profile':name}, 'json':json})
                write(fields); check()
                bad = dict(fields); bad['nrofDownlinkSymbols'] += 1
                write(bad)
                with self.assertRaises(AssertionError):check()


if __name__ == '__main__':
    unittest.main()
