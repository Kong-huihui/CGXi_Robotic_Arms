"""Review/apply three cache-line alignment attributes; inspect an ELF separately.

Default is dry-run. Does not compile, launch RF, or connect to a host.
Examples:
  python3 patch_align_transport_counters.py --source driver-source/dpdkrf_lib.c
  python3 patch_align_transport_counters.py --source driver-source/dpdkrf_lib.c --apply
  python3 patch_align_transport_counters.py --check-lib OAI_IF/libdpdkrf.so --require-aligned
"""
import argparse
import difflib
import json
from pathlib import Path
import re
import subprocess


NAMES = ('lastFrameIdxRx', 'lastFrameIdxTx', 'lastSeqRx')


def aligned_source(original):
    revised = original
    for name in NAMES:
        pattern = re.compile(r'(?m)^(int64_t\s+' + name + r'\[2\])'
                             r'(\s+__attribute__\(\(aligned\(64\)\)\))?'
                             r'(\s*=\s*\{\s*-2\s*,\s*-2\s*\}\s*;)')
        matches = list(pattern.finditer(revised))
        if len(matches) != 1:
            raise ValueError('Expected exactly one known int64_t[2] definition: ' + name)
        revised = pattern.sub(r'\1 __attribute__((aligned(64)))\3', revised)
    # Removing just these attributes must recover the exact original except
    # attributes that were already present. No initializer/type/function edits.
    def normalize(value):
        for name in NAMES:
            value = re.sub(r'(int64_t\s+' + name + r'\[2\])\s+__attribute__\(\(aligned\(64\)\)\)', r'\1', value)
        return value
    assert normalize(revised) == normalize(original)
    return revised


def inspect_library(path):
    result = subprocess.run(['nm', '-D', '-S', '--defined-only', str(path)],
                            text=True, capture_output=True, check=True)
    symbols = {}
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) == 4 and fields[3] in NAMES:
            address, size = int(fields[0], 16), int(fields[1], 16)
            symbols[fields[3]] = {'address': hex(address), 'size': size,
                                   'offset_in_line': address % 64, 'cacheline': hex(address & ~63)}
    assert set(symbols) == set(NAMES), 'Missing exported counter symbol'
    assert all(value['size'] == 16 for value in symbols.values()), 'Array ABI size changed'
    aligned = all(value['offset_in_line'] == 0 for value in symbols.values())
    separate = len({value['cacheline'] for value in symbols.values()}) == len(NAMES)
    return {'library': str(path), 'symbols': symbols,
            'all_64byte_aligned': aligned, 'all_separate_cachelines': separate,
            'array_type_and_size_unchanged': True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--check-lib', type=Path)
    parser.add_argument('--require-aligned', action='store_true')
    args = parser.parse_args()
    assert args.source or args.check_lib
    assert not args.apply or args.source
    if args.source:
        original = args.source.read_text(encoding='utf-8')
        revised = aligned_source(original)
        if args.apply:
            if revised != original:
                backup = args.source.with_name(args.source.name + '.before-counter64')
                with backup.open('x', encoding='utf-8', newline='\n') as stream:
                    stream.write(original)
                args.source.write_text(revised, encoding='utf-8', newline='\n')
            print(json.dumps({'source': str(args.source), 'changed': revised != original,
                              'only_changed_counter_alignment': True}))
        else:
            print(''.join(difflib.unified_diff(original.splitlines(True), revised.splitlines(True),
                                              fromfile=str(args.source), tofile=str(args.source))), end='')
    if args.check_lib:
        result = inspect_library(args.check_lib)
        print(json.dumps(result, indent=2))
        if args.require_aligned and not (result['all_64byte_aligned'] and result['all_separate_cachelines']):
            raise SystemExit(1)


if __name__ == '__main__':
    main()
