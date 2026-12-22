"""Source-derived gNB ring model. No hardware, SSH, or production mutations."""
from collections import Counter
from pathlib import Path
import ctypes
import hashlib
import json
import random
import re

ROOT = Path(__file__).resolve().parent
N, S, P, DELAY, LEAD, EXT = 1228800, 61440, 2048, 93, 64, 320


def old_offset(timestamp, epoch, delay=DELAY):
    # Existing x86 GCC uint64 subtraction followed by signed 32-bit conversion.
    x = ctypes.c_int32((timestamp - epoch - delay) & ((1 << 64) - 1)).value
    if x >= N:
        x -= N
    return x if 0 <= x <= N else None


def new_offset(timestamp, delay=DELAY):
    return (timestamp - delay) % N


def ranges(offset, count):
    left = max(0, offset + count - N)
    return [(offset, count - left), (0, left)]


def run():
    current = (ROOT / 'current_oai_if.c').read_text(encoding='utf-8')
    candidate = (ROOT / 'gnb_ring_preview/oai_if.c').read_text(encoding='utf-8')
    # Patch must leave copy, publication, and late accounting exactly unchanged.
    tail = '\n\tif (txaddr_offset + nsamps'
    suffix = '\nvoid trx_dpdkrf_gainRx'
    def unchanged_part(s):
        start = s.index(tail, s.index('int32_t trx_dpdkrf_write'))
        return s[start:s.index(suffix, start)]
    assert unchanged_part(current) == unchanged_part(candidate)
    rng = random.Random(61114)
    accepted = rejected = copied_points = 0
    cases = []
    epochs = [N, 1000*N, 4876247040000, (1 << 44)//N*N]
    for epoch in epochs:
        for delta in [-2*N, -N, -S, -EXT, 0, 1, 92, 93, 94,
                      N-1, N, N+92, N+93, 2*N+93, 2*N+94]:
            cases.append((epoch, epoch+delta))
        cases += [(epoch, epoch+rng.randrange(-N, 3*N)) for _ in range(4000)]
    for epoch, timestamp in cases:
        if timestamp < 0:
            continue
        old, new = old_offset(timestamp, epoch), new_offset(timestamp)
        if old is None:
            rejected += 1
            continue
        accepted += 1
        assert old % N == new
        for count in [1, P, S-93, S, S+EXT, N]:
            assert sum(length for _, length in ranges(old, count)) == count
            assert sum(length for _, length in ranges(new, count)) == count
            for sample in {0, count//2, count-1}:
                assert (old+sample) % N == (new+sample) % N
                copied_points += 1

    # Reader uses continuous stamps and offset; each wrap sets epoch=end-left.
    stamp, offset, epoch = 4876247040000, 0, 4876247040000
    for _ in range(10000):
        count = rng.choice([1, 2048, 4376, 61440, 61760, N])
        left = max(0, offset+count-N)
        stamp += count
        offset += count
        if offset >= N:
            offset = left
            epoch = stamp-left
        assert epoch % N == 0 and stamp == epoch+offset

    # Normal RU sl_ahead=6: after reading slot r, writer targets r+6.
    # Include 320 sample burst extension at the beginning of a DL burst.
    normal = 0
    for frame in range(20):
        for slot in range(20):
            read_start = (1000+frame)*N + slot*S
            read_end = read_start+S
            epoch = read_end//N*N
            for ext in [0, EXT]:
                timestamp = read_start+6*S-ext
                assert old_offset(timestamp, epoch) == new_offset(timestamp)
                normal += 1

    # Frame boundary rejection after RU has advanced epoch to E. At the first
    # possible publication of E, RX superpacket E/P has been copied and bank0
    # TX with packet lead8 superpackets has already been copied into an mbuf.
    # Therefore [E+8P,E+9P) is already irretrievable, even before TX margin reads.
    consumed_end = (LEAD//8+1)*P
    timestamp = -EXT  # relative to E; actual E is positive
    target_start = timestamp-DELAY
    count = S+EXT
    already_copied = min(count, max(0, consumed_end-target_start))
    boundary = {
        'timestamp_relative_to_epoch': timestamp,
        'wire_ring_target_start_relative_to_epoch': target_start,
        'old_offset_rejected': old_offset(1000*N+timestamp, 1000*N) is None,
        'new_offset': new_offset(1000*N+timestamp),
        'write_samples_assuming_full_DL_slot_and_extension': count,
        'earliest_poll_consumed_end_relative_to_epoch': consumed_end,
        'minimum_first_samples_already_copied': already_copied,
        'already_copied_us': already_copied/122.88,
        'maximum_remaining_samples_mod_patch_can_salvage': count-already_copied,
        'maximum_salvage_fraction': (count-already_copied)/count,
        'limitation': 'Ideal immediate memcpy; any processing delay further reduces salvage. Cannot recover first DL symbols/PDCCH already copied.'
    }
    log = (ROOT.parents[1]/'private_snapshots/recent/udp125/gnb/radio.log').read_text(errors='replace')
    first = int(re.search(r'first slot 0:.*timestamp (\d+)', log)[1])
    logged = []
    for m in re.finditer(r'txaddr_offset (-?\d+), slot0_timestamp \((\d+)\), timestamp \((\d+)\)', log):
        offset, e, t = map(int, m.groups())
        assert old_offset(t, e) is None
        assert offset == ctypes.c_int32(t-e-DELAY).value
        logged.append({'line':log[:m.start()].count('\n')+1,
                       'offset':offset, 'timestamp':t, 'epoch':e,
                       'sample_seconds_from_first_slot0':(t-first)/122880000,
                       'max_remaining_full_slot_samples': max(0, min(S+EXT, t-e-DELAY+S+EXT-consumed_end))})
    summary = {
        'status':'PASS', 'source_copy_suffix_unchanged':True,
        'original_accepted_cases_identical_offsets':accepted,
        'original_rejected_cases':rejected, 'identical_copy_sample_checks':copied_points,
        'reader_variable_length_epoch_invariant_cases':10000,
        'sl_ahead6_full_slot_cases_including_extension':normal,
        'boundary_partial_salvage':boundary,
        'udp125':{'first_slot0':first,'rejections_visible':len(logged),
                  'offset_counts':dict(Counter(str(x['offset']) for x in logged)),
                  'sample_seconds_min':min(x['sample_seconds_from_first_slot0'] for x in logged),
                  'sample_seconds_max':max(x['sample_seconds_from_first_slot0'] for x in logged),
                  'events':logged,
                  'timing_caution':'stdio lines can flush long after original event; line ordering against OAI async logging does not define a loaded measurement window.'},
        'sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [ROOT/'current_oai_if.c', ROOT/'current_dpdkrf_lib.c', ROOT/'gnb_ring_preview/oai_if.c']}
    }
    (ROOT/'model-results.json').write_text(json.dumps(summary, indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ['udp125','sha256']}))


if __name__ == '__main__':
    run()
