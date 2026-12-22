"""Verify patch application and replay the DL DCI template lifetime offline."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[1]
SOURCE = Path("openair2/NR_UE_PHY_INTERFACE/NR_IF_Module.c")
ARCHIVE = WORKSPACE / "audit_resync_20261114/timing/source/ue" / SOURCE
PATCH = HERE / "preserve-dl-dci-widths.patch"
PREIMAGE_SHA256 = "a4f6e4f7b062b2bb224f3f99a038b938aee98a7adeeb2b90dd379c1c78071509"
POSTIMAGE_SHA256 = "d83a14ba0ed277a3da5384322e01a7a17204e515c969fd0a8b6b1bf231f29531"

DL_10 = "1_0"
DL_11 = "1_1"
UL_01 = "0_1"


@dataclass(frozen=True)
class Candidate:
    format: str
    first_cce: int
    accepted: bool = True


class MissingWidth(ValueError):
    """An accepted candidate encountered a cleared PDCCH field template."""


def clears_during_iteration(source):
    start = source.index("    for (int i = 0; i < dl_info->dci_ind->number_of_dcis; i++) {")
    end = source.index("\n    }\n", start)
    release = source.index("    dl_info->dci_ind = NULL;", end)
    clear = source.index("memset(def_dci_pdu_rel15, 0, sizeof(*def_dci_pdu_rel15));", start)
    if clear >= release:
        raise AssertionError("The DCI template must be cleared before releasing the indication.")
    return clear < end


def replay(candidates, clear_immediately, templates, slot):
    handled_formats = set()
    responses = []
    for candidate in candidates:
        if candidate.format not in (DL_10, DL_11) or not candidate.accepted:
            continue
        key = (slot, candidate.format)
        if templates[key] == 0:
            raise MissingWidth(f"Format {candidate.format} candidate at CCE {candidate.first_cce}")
        responses.append((candidate.format, candidate.first_cce))
        handled_formats.add(candidate.format)
        if clear_immediately:
            templates[key] = 0
    if not clear_immediately:
        for format_ in handled_formats:
            templates[(slot, format_)] = 0
    return responses


class BatchLifetimeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        original = ARCHIVE.read_bytes()
        if hashlib.sha256(original).hexdigest() != PREIMAGE_SHA256:
            raise ValueError("The archived source does not match the reviewed patch preimage.")
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / SOURCE
            target.parent.mkdir(parents=True)
            target.write_bytes(original)
            apply = ["git", "-c", "core.autocrlf=false", "apply"]
            subprocess.run([*apply, "--check", str(PATCH)], cwd=directory, check=True)
            subprocess.run([*apply, str(PATCH)], cwd=directory, check=True)
            patched = target.read_bytes()
        if hashlib.sha256(patched).hexdigest() != POSTIMAGE_SHA256:
            raise ValueError("Applied source differs from the reviewed postimage.")
        cls.original_in_loop = clears_during_iteration(original.decode())
        cls.patched_in_loop = clears_during_iteration(patched.decode())

    def test_two_distinct_accepted_dci_11_candidates(self):
        candidates = [Candidate(DL_11, 0), Candidate(DL_11, 8)]
        templates = {(5, DL_11): 2, (5, DL_10): 16, (6, DL_11): 2}
        with self.assertRaisesRegex(MissingWidth, "CCE 8"):
            replay(candidates, self.original_in_loop, templates.copy(), 5)
        self.assertEqual(replay(candidates, self.patched_in_loop, templates, 5), [(DL_11, 0), (DL_11, 8)])
        self.assertEqual(templates, {(5, DL_11): 0, (5, DL_10): 16, (6, DL_11): 2})

    def test_only_accepted_downlink_formats_are_cleared(self):
        candidates = [Candidate(UL_01, 0), Candidate(DL_11, 8, accepted=False), Candidate(DL_10, 16)]
        templates = {(5, DL_11): 2, (5, DL_10): 16, (5, UL_01): 2}
        self.assertEqual(replay(candidates, self.patched_in_loop, templates, 5), [(DL_10, 16)])
        self.assertEqual(templates, {(5, DL_11): 2, (5, DL_10): 0, (5, UL_01): 2})

    def test_both_accepted_downlink_formats_reset_after_batch(self):
        candidates = [Candidate(DL_11, 0), Candidate(DL_10, 8), Candidate(DL_11, 16)]
        templates = {(5, DL_11): 2, (5, DL_10): 16}
        expected = [(DL_11, 0), (DL_10, 8), (DL_11, 16)]
        self.assertEqual(replay(candidates, self.patched_in_loop, templates, 5), expected)
        self.assertEqual(templates, {(5, DL_11): 0, (5, DL_10): 0})


if __name__ == "__main__":
    unittest.main()
