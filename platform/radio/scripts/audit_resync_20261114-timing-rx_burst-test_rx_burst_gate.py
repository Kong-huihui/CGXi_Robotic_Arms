"""Local-only negatives for the new runtime gate; no connection or radio."""
from pathlib import Path
import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('burst_gate', HERE / 'verify_gnb_rx_burst.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class Logs(unittest.TestCase):
    def test_default_has_no_print(self):
        result = gate.verify_log('normal startup\n', 64)
        self.assertTrue(result['verified'])
        self.assertFalse(result['configuration_line_observed'])

    def test_all_nondefault_values(self):
        for n in (8, 16, 32):
            with self.subTest(n=n):
                self.assertTrue(gate.verify_log(f'DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit={n}\n', n)['verified'])

    def test_log_rejections(self):
        bad = [
            '',
            'DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=32',
            'DPDKRF_POLL_CONFIG enabled=1 rx_burst_limit=16',
            'DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=16 extra=1',
            'DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=16\nDPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=16',
            'DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=16\nDPDKRF_POLL_DIAG rx_packets=60000',
            'DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=16\nInvalid DPDKRF_RX_BURST_LIMIT',
            'DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=',
        ]
        for text in bad:
            with self.subTest(text=text):
                self.assertFalse(gate.verify_log(text, 16)['verified'])

    def test_default_rejects_any_init(self):
        self.assertFalse(gate.verify_log('DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=64', 64)['verified'])

    def test_partial_final_record(self):
        self.assertFalse(gate.verify_log('DPDKRF_POLL_CONFIG enabled=0 rx_burst_limit=16', 16)['verified'])

    def test_bad_requested_limit(self):
        for n in (0, 17, 128, True, '16'):
            with self.subTest(n=n), self.assertRaises(ValueError):
                gate.verify_log('', n)


class Manifest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.work = self.root / 'private' / 'fixture16'
        self.work.mkdir(parents=True)
        self.files = {}
        for relative in gate.FILES:
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = ('fixture-' + relative).encode()
            path.write_bytes(raw)
            self.files[relative] = hashlib.sha256(raw).hexdigest()
        self.patch = patch.object(gate, 'FILES', self.files)
        self.patch.start()
        self.manifest = {
            'role': 'gnb',
            'command': ['taskset', '-c', '8-15', str(self.root / 'ran/build-dpdkrf/nr-softmodem'), '-O', str(self.work / 'run.conf')],
            'env': {'DPDKRF_RX_BURST_LIMIT': '16', 'DPDKRF_PACKET_LEAD': '64', 'DPDKRF_RX_CORE': '4',
                    'DPDKRF_GNB_SISO_COPY_MODE': 'both', 'LD_LIBRARY_PATH': str(self.root / 'deps-haswell/lib')},
            'files': {str(self.root / rel): digest for rel, digest in self.files.items()},
        }

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_binding(self):
        b = gate.launch_binding(self.root, self.work, self.manifest, 16)
        self.assertEqual(b['case'], 'fixture16')
        self.assertEqual(b['limit'], 16)
        self.assertEqual(b['helper_sha256'], gate.sha(HERE / 'verify_gnb_rx_burst.py'))

    def test_environment_negatives(self):
        changes = [('DPDKRF_RX_BURST_LIMIT', '32'), ('DPDKRF_PACKET_LEAD', '128'), ('DPDKRF_RX_CORE', '6'),
                   ('DPDKRF_GNB_SISO_COPY_MODE', 'off'), ('DPDKRF_POLL_DIAG', '1'),
                   ('DPDKRF_CONTROL_ONLY', '0'), ('DPDKRF_GNB_REUSE_RX_MBUF', '1'),
                   ('DPDKRF_GNB_TX_ZERO_CACHE', '1'), ('LD_PRELOAD', '/tmp/foreign.so'), ('LD_AUDIT', '/tmp/foreign.so')]
        for k, v in changes:
            with self.subTest(k=k):
                m = copy.deepcopy(self.manifest)
                m['env'][k] = v
                with self.assertRaises(ValueError):
                    gate.validate_manifest(self.root, self.work, m, 16)

    def test_role_case_and_command_negatives(self):
        mutations = [lambda m: m.update(role='ue'), lambda m: m['command'].__setitem__(0, 'foreign'),
                     lambda m: m['command'].__setitem__(3, '/foreign/nr-softmodem'),
                     lambda m: m['command'].__setitem__(-1, str(self.work.parent / 'other/run.conf'))]
        for mutate in mutations:
            m = copy.deepcopy(self.manifest)
            mutate(m)
            with self.assertRaises(ValueError):
                gate.validate_manifest(self.root, self.work, m, 16)

    def test_foreign_binary_and_manifest_hash(self):
        for relative in self.files:
            with self.subTest(relative=relative):
                path = self.root / relative
                raw = path.read_bytes()
                path.write_bytes(raw + b'foreign')
                with self.assertRaises(ValueError):
                    gate.validate_manifest(self.root, self.work, self.manifest, 16)
                path.write_bytes(raw)
                m = copy.deepcopy(self.manifest)
                m['files'][str(path)] = '0' * 64
                with self.assertRaises(ValueError):
                    gate.validate_manifest(self.root, self.work, m, 16)

    def test_mapping_identity_for_all_three_files(self):
        with patch.object(gate.os, 'major', lambda _: 0, create=True), patch.object(gate.os, 'minor', lambda _: 0, create=True):
            rows = [f'1000-2000 r-xp 00000000 00:00 {(self.root / rel).stat().st_ino} {self.root / rel}' for rel in self.files]
            gate.verify_mappings('\n'.join(rows), self.root)
            for i in range(3):
                for altered in ('missing', 'deleted', 'wronginode', 'foreignpath'):
                    with self.subTest(file=i, altered=altered):
                        modified = rows.copy()
                        if altered == 'missing':modified.pop(i)
                        elif altered == 'deleted':modified[i] += ' (deleted)'
                        elif altered == 'wronginode':
                            row = modified[i].split();row[4] = '0';modified[i] = ' '.join(row)
                        else:
                            row = modified[i].split();row[5] = '/foreign/' + Path(row[5]).name;modified[i] = ' '.join(row)
                        with self.assertRaises(ValueError):gate.verify_mappings('\n'.join(modified), self.root)


if __name__ == '__main__':
    unittest.main(verbosity=2)
