"""Exercise the sealed UE switch using local file fixtures and injected faults."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import switch


HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[1]
ONLINE_ASSETS = WORKSPACE / 'so101_migration_20261119/online_recovery/assets'
PROCEDURES = WORKSPACE / 'private_snapshots/ulcap_ue_dci_20261123/nr_ue_procedures.c'
CANDIDATE_MAIN = b'isolated candidate main test fixture'


def portable_write(path, data, metadata=None):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(data)
        temporary = Path(stream.name)
    if metadata is not None:
        os.chmod(temporary, metadata['mode'])
        os.utime(temporary, ns=(metadata['mtime_ns'], metadata['mtime_ns']))
    os.replace(temporary, path)


class SwitchTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.operation = self.root / 'private/ulcap_ue_dci_test'
        self.operation.mkdir(parents=True)
        self.addCleanup(patch.stopall)

        guard = 'scripts/ul_mcs_table_guard.py'
        guard_file = self.operation / guard
        guard_file.parent.mkdir()
        guard_file.write_bytes((HERE.parent / 'ue_ul_guard.before.py').read_bytes())
        subprocess.run(['git', '-c', 'core.autocrlf=false', 'apply', str(HERE.parent / 'ue-ul-xer-guard.patch')],
                       cwd=self.operation, check=True)
        self.assertEqual(switch.file_sha(guard_file), switch.HELPERS[guard])
        self.proposed_sha = switch.sha(CANDIDATE_MAIN)
        originals = {name: (ONLINE_ASSETS / name).read_bytes() for name in switch.REGISTRIES | switch.HELPERS}
        originals[guard] = guard_file.read_bytes()
        self.assertEqual(switch.describe(originals), switch.REGISTRIES | switch.HELPERS)

        self.baseline_main = b'baseline main test fixture'
        original_main_sha = switch.sha(self.baseline_main)
        for name, data in originals.items():
            originals[name] = data.replace(switch.BASELINE[switch.MAIN].encode(), original_main_sha.encode())
            if name in switch.REGISTRIES:
                old_path = (switch.ROOT / switch.MAIN).as_posix().encode()
                new_path = json.dumps(str(self.root / switch.MAIN))[1:-1].encode()
                originals[name] = originals[name].replace(old_path, new_path)
        test_helpers = {name: switch.sha(originals[name]) for name in switch.HELPERS}
        for dependent, dependency in ((switch.FO, switch.PRACH), (switch.LLR, switch.PRACH), (switch.LLR, switch.FO)):
            originals[dependent] = originals[dependent].replace(switch.HELPERS[dependency].encode(),
                                                                  test_helpers[dependency].encode())
            test_helpers[dependent] = switch.sha(originals[dependent])
        originals[switch.MAIN] = self.baseline_main
        originals[switch.SOURCE] = b'source preimage'
        self.originals = originals
        baseline = switch.describe(originals)
        test_registries = {name: baseline[name] for name in switch.REGISTRIES}
        source_after = b'source candidate'
        patch.multiple(switch, BASELINE=baseline, HELPERS=test_helpers, REGISTRIES=test_registries,
                       AFTER_SOURCE_SHA=switch.sha(source_after)).start()
        patch.object(switch, 'git_state', return_value={'head': 'offline-fixture'}).start()
        patch.object(switch, 'atomic_write', side_effect=portable_write).start()
        patch.object(switch, 'sync_dir', return_value=None).start()

        for name, data in originals.items():
            self.write(self.root / name, data)
        for name in switch.UNCHANGED:
            data = PROCEDURES.read_bytes() if name == switch.UNCHANGED[-1] else name.encode()
            self.write(self.root / name, data)
        self.immutable_path = self.operation / 'immutable-input'
        self.write(self.immutable_path, b'immutable build input')
        self.write(self.operation / 'stage/source' / switch.SOURCE_REL, source_after)
        self.write(self.operation / 'stage/nr-uesoftmodem', CANDIDATE_MAIN)
        receipt = {'schema': 1, 'status': 'isolated_built_not_installed', 'operation': str(self.operation),
                   'active_main_sha256': original_main_sha, 'baseline_link_sha256': original_main_sha,
                   'source_before_sha256': baseline[switch.SOURCE], 'source_candidate_sha256': switch.AFTER_SOURCE_SHA,
                   'patch_sha256': switch.PATCH_SHA, 'changed_archive_members': ['NR_IF_Module.c.o'],
                   'protected_unchanged': True, 'rf_started': False, 'production_files_replaced': False,
                   'candidate_path': str(self.operation / 'stage/nr-uesoftmodem'),
                   'candidate_main_sha256': self.proposed_sha, 'protected_inputs': {
                       str(path): switch.identity(path) for path in
                       (self.root / switch.MAIN, self.root / switch.SOURCE, self.immutable_path)}}
        self.receipt = json.dumps(receipt).encode()
        self.write(self.operation / 'built-manifest.json', self.receipt)
        self.original_metadata = {name: switch.read_meta(self.root / name) for name in self.originals}

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def run_action(self, action, receipt_sha=None, idle=lambda: None):
        return switch.switch(self.root, self.operation, receipt_sha or switch.sha(self.receipt), action, idle)

    def assert_restored(self):
        for name, original in self.originals.items():
            self.assertEqual((self.root / name).read_bytes(), original, name)
            self.assertEqual(switch.read_meta(self.root / name), self.original_metadata[name], name)

    def test_verify_then_install_and_restore_exactly(self):
        self.assertEqual(self.run_action('verify')['status'], 'verified_no_changes')
        self.assertFalse((self.operation / 'switch').exists())
        installed = self.run_action('install')
        self.assertEqual(installed['status'], 'installed_RF_OFF')
        self.assertEqual(len(installed['files']), 12)
        self.assertEqual((self.root / switch.MAIN).read_bytes(), CANDIDATE_MAIN)
        self.assertEqual(json.loads((self.root / switch.FO_REGISTRY).read_bytes())['prach_helper_sha256'],
                         installed['files'][switch.PRACH])
        self.assertIn(installed['files'][switch.PRACH].encode(), (self.root / switch.FO).read_bytes())
        self.assertIn(installed['files'][switch.FO].encode(), (self.root / switch.LLR).read_bytes())
        self.assertEqual(self.run_action('restore')['status'], 'restored_RF_OFF')
        self.assert_restored()

    def test_failure_during_second_target_rolls_back_first(self):
        def fail_second(path, data, metadata=None):
            if path == self.root / switch.FO_REGISTRY and data != self.originals[switch.FO_REGISTRY]:
                raise OSError('injected I/O failure')
            portable_write(path, data, metadata)

        with patch.object(switch, 'atomic_write', side_effect=fail_second):
            with self.assertRaisesRegex(OSError, 'injected I/O failure'):
                self.run_action('install')
        self.assertEqual(self.run_action('verify')['status'], 'restored_RF_OFF')
        self.assert_restored()

    def test_rejects_changed_receipt_and_immutable_input(self):
        with self.assertRaisesRegex(RuntimeError, 'Unexpected SHA-256'):
            self.run_action('install', '0' * 64)
        self.write(self.immutable_path, b'changed build input')
        with self.assertRaisesRegex(RuntimeError, 'Immutable build input changed'):
            self.run_action('install')
        self.assert_restored()


if __name__ == '__main__':
    unittest.main()
