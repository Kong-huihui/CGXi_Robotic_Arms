"""Apply the source-bound PUSCH energy diff offline and check its allocation geometry."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RELATIVE_SOURCE = Path("openair1/PHY/NR_TRANSPORT/nr_ulsch_demodulation.c")
ORIGINAL = ROOT / "private_snapshots/ul_receiver_source_20261116" / RELATIVE_SOURCE
ORIGINAL_SHA256 = "3d974a2147214cf620c9492177c802e6ab8e20f6ec79f3cc676c2de97e28485e"
PATCH = HERE / "same-symbol-fft-energy.patch"


def apply_exact_diff(original, diff):
    source = original.splitlines(keepends=True)
    lines = diff.splitlines(keepends=True)
    assert lines[0] == f"--- a/{RELATIVE_SOURCE.as_posix()}\n"
    assert lines[1] == f"+++ b/{RELATIVE_SOURCE.as_posix()}\n"
    output = []
    cursor = 0
    patch_line = 2
    hunks = 0
    while patch_line < len(lines):
        header = re.fullmatch(r"@@ -(\d+),(\d+) \+(\d+),(\d+) @@\n", lines[patch_line])
        assert header is not None
        start, old_count, new_start, new_count = map(int, header.groups())
        assert cursor <= start - 1 <= len(source)
        output.extend(source[cursor:start - 1])
        cursor = start - 1
        first_output_line = len(output)
        assert first_output_line == new_start - 1
        first_source_line = cursor
        patch_line += 1
        while patch_line < len(lines) and not lines[patch_line].startswith("@@"):
            marker, content = lines[patch_line][0], lines[patch_line][1:]
            assert marker in " +-"
            if marker in " -":
                assert source[cursor] == content, f"Source mismatch at line {cursor + 1}"
                cursor += 1
            if marker in " +":
                output.append(content)
            patch_line += 1
        assert cursor - first_source_line == old_count
        assert len(output) - first_output_line == new_count
        hunks += 1
    assert hunks == 3
    return "".join(output + source[cursor:])


def check_geometry():
    fft_size, first_carrier, bwp_rbs = 4096, 2458, 273
    wraps = 0
    legal = 0
    for rb_start in range(bwp_rbs):
        logical_start = rb_start * 12
        physical_start = (first_carrier + logical_start) % fft_size
        for rbs in range(1, bwp_rbs - rb_start + 1):
            width = rbs * 12
            head = min(width, fft_size - physical_start)
            tail = width - head
            assert head > 0 and tail >= 0
            assert 0 <= (physical_start + width - 1) % fft_size < fft_size
            assert physical_start + head <= fft_size
            if tail:
                assert physical_start + head == fft_size
                assert (physical_start + width - 1) % fft_size == tail - 1
                assert (logical_start + width - 1) % fft_size >= logical_start
                wraps += 1
            legal += 1
    assert legal == 37401 and wraps == 18769
    return {"legal_allocations": legal, "legacy_cross_symbol_allocations": wraps}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ORIGINAL)
    parser.add_argument("--cc", help="C compiler for the standalone harness, e.g. gcc or clang")
    parser.add_argument("--sanitize", action="store_true", help="Use ASan and UBSan with the C harness")
    args = parser.parse_args()
    assert not args.sanitize or args.cc
    before = args.source.read_bytes()
    assert hashlib.sha256(before).hexdigest() == ORIGINAL_SHA256
    after = apply_exact_diff(before.decode("utf-8"), PATCH.read_text(encoding="utf-8"))
    helper = re.search(r"^static uint32_t pusch_symbol_energy\([^\n]+\n\{\n.*?^\}\n",
                       after, re.MULTILINE | re.DOTALL)
    assert helper is not None
    assert after.count("symb_energy += pusch_symbol_energy(ul_symbol, fft_size, fft_start, num_sc);") == 1
    noise = """    pusch_vars->ulsch_noise_power[aa_pusch] +=
        average_u32(&n0_subband_power[aarx][rel15_ul->bwp_start + rel15_ul->rb_start], rel15_ul->rb_size);
"""
    assert after.count(noise) == before.decode("utf-8").count(noise) == 1
    report = {"original_sha256": ORIGINAL_SHA256,
              "patched_sha256": hashlib.sha256(after.encode("utf-8")).hexdigest(),
              "patch_sha256": hashlib.sha256(PATCH.read_bytes()).hexdigest(),
              "noise_expression_preserved": True, **check_geometry(), "C_harness_run": False}
    if args.cc:
        with tempfile.TemporaryDirectory(dir=HERE) as directory:
            tmp = Path(directory)
            (tmp / "candidate_energy.inc").write_bytes(helper[0].encode("utf-8"))
            binary = tmp / "energy_harness.exe"
            flags = ["-std=c11", "-O2", "-Wall", "-Wextra", "-Werror"]
            if args.sanitize:
                flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
            subprocess.run([args.cc, *flags, "-I", str(tmp), str(HERE / "energy_harness.c"),
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
        report["C_harness_run"] = True
        report["C_harness_sanitized"] = args.sanitize
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
