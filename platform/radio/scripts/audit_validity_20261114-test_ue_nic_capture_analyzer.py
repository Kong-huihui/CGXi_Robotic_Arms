"""Synthetic bounded fixtures; no network, radio or production edits."""
from pathlib import Path
import copy
import json
import struct
import tempfile
from analyze_ue_nic_capture import analyze

results = []


def save(path, data):
    path.write_text(json.dumps(data))


def fixture(base):
    tx, nic = base/'tx', base/'nic'
    tx.mkdir(); nic.mkdir()
    n, delay = 61440, 1473
    start = ((1 << 33)-5)*960 + 137
    ts = start+delay
    scaled = b''.join(struct.pack('<hh', (j % 35-17)*16, (j % 43-21)*16) for j in range(n))
    save(tx/'capture-completion.json', dict(schema=1, records_exported=1, max_records=16, complete=False, export_at_normal_exit=True))
    save(tx/'write-00.json', dict(schema=1, id=0, nic_target_id=0, hardware_timestamp=ts,
        complex_samples=n, cc=1, antenna=0, copied_after_lower_return=True, lower_return=n))
    (tx/'write-00-scaled.iq16').write_bytes(scaled)
    save(nic/'target-00.json', dict(schema=1, target_id=0, hardware_timestamp=ts, complex_samples=n))
    for i in range(8):
        q = (start+(n-1)*i//7)//960
        offset = q*960-start
        raw = bytearray(7730)
        struct.pack_into('<Q', raw, 42, 0x1111000000000000 | (q & 65535))
        lo, hi = max(0, -offset), min(960, n-offset)
        raw[50+lo*4:50+hi*4] = scaled[(offset+lo)*4:(offset+hi)*4]
        (nic/f'packet-{i:03d}.bin').write_bytes(raw)
        save(nic/f'packet-{i:03d}.json', dict(schema=1, packet_id=i, target_id=0,
            target_hardware_timestamp=ts, target_samples=n, sequence_absolute=q,
            wire_sequence_bits=16, point_mask=1 << i, packet_len=7730, segment_len=7730,
            segments=1, ring_offset=(q % 1280)*960, logical_port=0, physical_port=0,
            delay_samples=delay, batch_index=i, batch_requested=9, batch_accepted=7,
            driver_accepted=i < 7, airtime_proven=False))
    save(nic/'nic-capture-completion.json', dict(schema=1, targets_exported=1, packets_exported=8,
        max_targets=16, max_packets=128, export_at_normal_exit=True, airtime_proven=False))
    return tx, nic


def run(name, mutate=None, rejected=False, predicate=lambda r: True):
    with tempfile.TemporaryDirectory() as temp:
        tx, nic = fixture(Path(temp))
        if mutate: mutate(tx, nic)
        try:
            result = analyze(tx, nic)
            passed = not rejected and predicate(result)
        except (ValueError, FileNotFoundError, KeyError):
            passed = rejected
        results.append(dict(test=name, passed=passed))


def edit(nic, file, key, value):
    path=nic/file; d=json.loads(path.read_text()); d[key]=value; save(path,d)


def corrupt_payload(tx, nic):
    path=nic/'packet-001.bin'; raw=bytearray(path.read_bytes()); raw[60] ^= 1; path.write_bytes(raw)


def missing_point(tx, nic):
    (nic/'packet-007.json').unlink(); (nic/'packet-007.bin').unlink()
    edit(nic, 'nic-capture-completion.json', 'packets_exported', 7)


run('exact_2pow33_crossing_ringwrap_partial_accept', predicate=lambda r:
    r['all_compared_payload_bytes_equal'] and r['all_target_points_observed'] and
    r['accepted_packets']==7 and r['packets_with_nonzero_overlap']==8 and not r['airtime_proven'])
run('actual_payload_mismatch_reported', corrupt_payload, predicate=lambda r:
    r['mismatched_bytes']==1 and not r['all_compared_payload_bytes_equal'])
run('missed_point_incomplete_not_zero', missing_point, predicate=lambda r:
    r['all_compared_payload_bytes_equal'] and not r['all_target_points_observed'])
run('metadata_declares_missing_packet', lambda t,n:(n/'packet-007.bin').unlink(), rejected=True)
run('wrong_control_type', lambda t,n:(n/'packet-000.bin').write_bytes(b'\0'*7730), rejected=True)
run('false_acceptance_claim', lambda t,n:edit(n,'packet-007.json','driver_accepted',True), rejected=True)
run('wrong_ring_offset', lambda t,n:edit(n,'packet-000.json','ring_offset',13), rejected=True)
run('wrong_target_timestamp', lambda t,n:edit(n,'packet-000.json','target_hardware_timestamp',0), rejected=True)
run('duplicate_point', lambda t,n:edit(n,'packet-001.json','point_mask',1), rejected=True)
run('point_not_in_packet', lambda t,n:edit(n,'packet-000.json','point_mask',128), rejected=True)
run('truncated_packet', lambda t,n:(n/'packet-000.bin').write_bytes(b'\0'*7000), rejected=True)
run('multi_segment_rejected', lambda t,n:edit(n,'packet-000.json','segments',2), rejected=True)
run('stale_extra_metadata', lambda t,n:save(n/'packet-127.json',{}), rejected=True)
run('airtime_claim_rejected', lambda t,n:edit(n,'packet-000.json','airtime_proven',True), rejected=True)
run('wrong_adapter_target_binding', lambda t,n:edit(t,'write-00.json','nic_target_id',-1), rejected=True)
output={'tests':results,'passed':sum(x['passed'] for x in results),'total':len(results),
        'scope':'Synthetic serializer/geometry tests; no real NIC/RF measurements'}
(Path(__file__).parent/'ue-nic-capture-analyzer-tests.json').write_text(json.dumps(output,indent=2)+'\n')
print(json.dumps(output,indent=2))
assert output['passed']==output['total']
