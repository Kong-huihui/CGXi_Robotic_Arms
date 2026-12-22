"""Read-only, offline comparison of bounded UE adapter and NIC snapshots.

Exact payload matches establish host data correspondence only. A TX burst return
does not establish FPGA reception, RF airtime, or gNB PRACH reception.
"""
from pathlib import Path
from array import array
import argparse
import hashlib
import json
import struct
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def integer(value, minimum, maximum, name):
    require(type(value) is int and minimum <= value <= maximum, name)
    return value


def read_json(path):
    return json.loads(path.read_text())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def iq_stats(raw):
    values = array('h', raw)
    if sys.byteorder != 'little':
        values.byteswap()
    return {'peak_component': max((abs(x) for x in values), default=0),
            'nonzero_complex': sum(bool(values[i] or values[i+1]) for i in range(0, len(values), 2))}


def analyze(txdir, nicdir):
    txdir, nicdir = Path(txdir), Path(nicdir)
    completion = read_json(nicdir / 'nic-capture-completion.json')
    require(completion['schema'] == 1 and completion['max_targets'] == 16 and
            completion['max_packets'] == 128 and completion['export_at_normal_exit'] is True and
            completion['airtime_proven'] is False, 'NIC completion schema')
    nt = integer(completion['targets_exported'], 0, 16, 'target count')
    np = integer(completion['packets_exported'], 0, 128, 'packet count')
    adapter_completion = read_json(txdir / 'capture-completion.json')
    require(adapter_completion['schema'] == 1 and adapter_completion['export_at_normal_exit'] is True,
            'adapter completion schema')
    nr = integer(adapter_completion['records_exported'], 0, 16, 'adapter count')
    require(adapter_completion['max_records'] == 16 and adapter_completion['complete'] == (nr == 16),
            'adapter completion count')
    target_paths = sorted(nicdir.glob('target-*.json'))
    packet_paths = sorted(nicdir.glob('packet-*.json'))
    require(len(target_paths) == nt and len(packet_paths) == np, 'missing or extra NIC metadata')
    require(len(list(nicdir.glob('packet-*.bin'))) == np, 'missing or extra NIC payload')
    require(len(list(txdir.glob('write-*.json'))) == nr, 'extra adapter records')
    targets = {}
    for i in range(nt):
        target = read_json(nicdir / f'target-{i:02d}.json')
        require(target['schema'] == 1 and target['target_id'] == i, 'target schema/index')
        ts = integer(target['hardware_timestamp'], 0, 2**64-1, 'target timestamp')
        n = integer(target['complex_samples'], 1, 65536, 'target length')
        require(i < nr, 'NIC target without completed adapter snapshot')
        adapter = read_json(txdir / f'write-{i:02d}.json')
        require(adapter['schema'] == 1 and adapter['id'] == i and adapter['nic_target_id'] == i and
                adapter['hardware_timestamp'] == ts and adapter['complex_samples'] == n and
                adapter['cc'] == 1 and adapter['antenna'] == 0 and
                adapter['copied_after_lower_return'] is True, 'adapter/target binding')
        scaled = (txdir / f'write-{i:02d}-scaled.iq16').read_bytes()
        require(len(scaled) == 4*n, 'scaled IQ size')
        targets[i] = {'timestamp': ts, 'samples': n, 'scaled': scaled, 'mask': 0,
                      'packets': [], 'bytes_compared': 0, 'mismatched_bytes': 0,
                      'scaled_sha256': digest(scaled), 'lower_full_write': adapter['lower_return'] == n}
    rows = []
    seen_ids = set()
    for path in packet_paths:
        p = read_json(path)
        pid = integer(p['packet_id'], 0, 127, 'packet ID')
        require(pid not in seen_ids and path.name == f'packet-{pid:03d}.json', 'packet duplicate/name')
        seen_ids.add(pid)
        tid = integer(p['target_id'], 0, max(0, nt-1), 'packet target')
        require(tid in targets, 'unknown target')
        t = targets[tid]
        require(p['schema'] == 1 and p['target_hardware_timestamp'] == t['timestamp'] and
                p['target_samples'] == t['samples'] and p['wire_sequence_bits'] == 16 and
                p['logical_port'] == 0 and p['airtime_proven'] is False, 'packet/target geometry')
        q = integer(p['sequence_absolute'], 0, (2**64-1-960)//960, 'absolute sequence')
        delay = integer(p['delay_samples'], 0, 1228800-1, 'delay')
        require(p['ring_offset'] == (q % 1280)*960, 'requires registered aligned SISO rate1 layout')
        raw = path.with_suffix('.bin').read_bytes()
        require(7730 <= len(raw) <= 8256 and len(raw) == p['packet_len'] and
                p['segment_len'] >= len(raw) and p['segments'] == 1, 'packet lengths/segments')
        word = struct.unpack_from('<Q', raw, 42)[0]
        require(word == (0x1111 << 48) | (q & 0xffff), 'DATA word/low16 sequence')
        requested = integer(p['batch_requested'], 1, 640, 'batch requested')
        accepted = integer(p['batch_accepted'], 0, requested, 'batch accepted')
        index = integer(p['batch_index'], 0, requested-1, 'batch index')
        require(type(p['driver_accepted']) is bool and p['driver_accepted'] == (index < accepted),
                'driver acceptance consistency')
        mask = integer(p['point_mask'], 1, 255, 'point mask')
        require(not mask & t['mask'], 'duplicate target point')
        t['mask'] |= mask
        source_offset = q*960 + delay - t['timestamp']
        first, last = max(0, -source_offset), min(960, t['samples']-source_offset)
        require(first < last, 'packet does not overlap target')
        for j in range(8):
            if mask & (1 << j):
                position = (t['samples']-1)*j//7
                require(source_offset <= position < source_offset+960, 'point outside packet')
        actual = raw[50+4*first:50+4*last]
        expected = t['scaled'][4*(source_offset+first):4*(source_offset+last)]
        require(len(actual) == len(expected) == 4*(last-first), 'overlap byte geometry')
        mismatches = sum(a != b for a, b in zip(actual, expected))
        row = {'packet_id': pid, 'target_id': tid, 'sequence_absolute': q,
               'wire_sequence_low16': q & 0xffff, 'source_offset_complex': source_offset,
               'target_overlap_complex': [source_offset+first, source_offset+last],
               'point_mask': mask, 'bytes_compared': len(actual), 'mismatched_bytes': mismatches,
               'driver_accepted': p['driver_accepted'], 'wire_sha256': digest(raw),
               'actual_iq': iq_stats(actual), 'expected_iq': iq_stats(expected)}
        rows.append(row)
        t['packets'].append(pid)
        t['bytes_compared'] += len(actual)
        t['mismatched_bytes'] += mismatches
    summary = []
    for tid, t in targets.items():
        summary.append({k: v for k, v in t.items() if k != 'scaled'} | {'target_id': tid,
                        'all_eight_points_observed': t['mask'] == 255})
    mismatches = sum(r['mismatched_bytes'] for r in rows)
    return {'schema': 1, 'targets': summary, 'packets': rows, 'targets_exported': nt,
            'packets_exported': np, 'bytes_compared': sum(r['bytes_compared'] for r in rows),
            'mismatched_bytes': mismatches, 'all_compared_payload_bytes_equal': bool(rows) and mismatches == 0,
            'all_target_points_observed': bool(nt) and all(t['mask'] == 255 for t in targets.values()),
            'accepted_packets': sum(r['driver_accepted'] for r in rows),
            'packets_with_nonzero_overlap': sum(r['actual_iq']['nonzero_complex'] > 0 for r in rows),
            'airtime_proven': False,
            'scope': 'Bounded host adapter-to-mbuf byte comparison and TX burst return. Does not prove FPGA reception, RF transmission, or gNB reception. Missing points are incomplete coverage, not zeros.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('txdir')
    parser.add_argument('nicdir')
    parser.add_argument('--output')
    args = parser.parse_args()
    result = analyze(args.txdir, args.nicdir)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({k: result[k] for k in ('targets_exported', 'packets_exported', 'bytes_compared',
                    'mismatched_bytes', 'all_compared_payload_bytes_equal', 'all_target_points_observed',
                    'accepted_packets', 'packets_with_nonzero_overlap', 'airtime_proven')}, indent=2))
