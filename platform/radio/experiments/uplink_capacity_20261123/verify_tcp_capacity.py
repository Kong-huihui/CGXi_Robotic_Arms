"""Independently verify receiver-accounted throughput for a capacity trial."""

import argparse
from bisect import bisect_left, bisect_right
import hashlib
from itertools import accumulate
import json
import math
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent.parent
TIME_TOLERANCE = 0.005


def require(condition, message):
    if not condition:
        raise ValueError(message)


def exact_sixty_second_lower_bound(rows, duration):
    if duration < 60:
        return None
    starts = [row['start'] for row in rows]
    ends = [row['end'] for row in rows]
    prefix = list(accumulate((row['bytes'] for row in rows), initial=0))
    windows = []
    for start in [*range(math.floor(duration - 60) + 1), duration - 60]:
        end = start + 60
        left = bisect_left(starts, start - 1e-8)
        right = bisect_right(ends, end + 1e-8)
        size = prefix[max(left, right)] - prefix[left]
        windows.append({'start_seconds': start, 'end_seconds': end, 'complete_interval_bytes': size,
                        'lower_bound_mbps': size * 8 / 60 / 1e6})
    return min(windows, key=lambda row: row['lower_bound_mbps'])


def verify(case):
    require(re.fullmatch(r'ulcap_[A-Za-z0-9_]+', case), 'Unexpected case name')
    folder = ROOT / 'evidence' / (case + '-tcp')
    paths = {key: folder / (key + '.json') for key in ('client', 'server', 'result')}
    raw_files = {key: path.read_bytes() for key, path in paths.items()}
    measurements = {key: json.loads(raw) for key, raw in raw_files.items()}
    client, server, result = (measurements[key] for key in ('client', 'server', 'result'))
    direction = result['direction']
    requested = result['requested_seconds']
    require(direction in ('ul', 'dl') and result['name'] == case + '-tcp', 'Unexpected measurement identity')
    require(result['client_exit'] == 0 and not result['error'] and not result.get('application_paced_tcp_mbps'),
            'Controller recorded an incomplete or paced TCP run')
    require(result['server_source'] == 'server_stdout_file' and result['full_window'] is True,
            'Missing complete locally sourced measurement')
    require(result['ue_route'][0]['dev'] == 'oaitun_ue1' and result['gnb_route'][0]['dev'] == 'ogstun',
            'User-plane route does not match both measured tunnel interfaces')
    settings = {'protocol': 'TCP', 'num_streams': 1, 'duration': requested, 'omit': 0,
                'reverse': int(direction == 'dl')}
    for name, document in (('client', client), ('server', server)):
        require(not document.get('error'), name + ' recorded an iperf error')
        observed = document['start']['test_start']
        require(all(observed.get(key) == value for key, value in settings.items()) and
                all(observed.get(key, 0) == 0 for key in ('bytes', 'blocks', 'target_bitrate', 'fqrate', 'bidir')),
                name + ' iperf settings differ')
    client_socket, = client['start']['connected']
    server_socket, = server['start']['connected']
    require(client['start']['cookie'] == server['start']['cookie'] and all(
        client_socket['local_' + key] == server_socket['remote_' + key] and
        client_socket['remote_' + key] == server_socket['local_' + key] for key in ('host', 'port')),
        'Client and server reported different test connections')
    require(client_socket['local_host'] == result['ue_ip'] and server_socket['local_host'] == '10.45.0.1',
            'Socket endpoints do not match the measured tunnel addresses')
    require(client['end']['sender_tcp_congestion'] == result['congestion'], 'Sender congestion control differs')
    receiver = server if direction == 'ul' else client
    final = receiver['end']['sum_received']
    require(final == result['receiver'] and final['sender'] is False, 'Direct receiver totals differ')
    duration = final['seconds']
    require(requested - .5 <= duration <= requested + 2 and
            abs(final['end'] - final['start'] - duration) <= TIME_TOLERANCE and abs(final['start']) <= TIME_TOLERANCE,
            'Incomplete or inconsistent final receiver duration')
    rate = final['bytes'] * 8 / duration / 1e6
    require(math.isclose(rate, final['bits_per_second'] / 1e6, rel_tol=1e-8) and
            math.isclose(rate, result['receiver_mbps'], rel_tol=1e-8), 'Receiver rate does not match bytes and duration')

    rows = [item['sum'] for item in receiver['intervals']]
    require(rows and all(row['sender'] is False and row['omitted'] is False and
                         type(row['bytes']) is int and row['bytes'] >= 0 and row['end'] > row['start'] and
                         abs(row['end'] - row['start'] - row['seconds']) <= TIME_TOLERANCE for row in rows),
            'Invalid receiver interval records')
    require(abs(rows[0]['start'] - final['start']) <= TIME_TOLERANCE and
            abs(rows[-1]['end'] - final['end']) <= TIME_TOLERANCE and all(
                abs(left['end'] - right['start']) <= TIME_TOLERANCE for left, right in zip(rows, rows[1:])),
            'Receiver intervals have gaps or incomplete endpoint coverage')
    require(sum(row['bytes'] for row in rows) == final['bytes'], 'Receiver interval and final byte counts differ')
    zeros = [{'start_seconds': row['start'], 'end_seconds': row['end']} for row in rows if row['bytes'] == 0]
    return {'case': case, 'direction': direction, 'requested_seconds': requested, 'actual_seconds': duration,
            'receiver_bytes': final['bytes'], 'receiver_mbps': rate, 'receiver_intervals': len(rows),
            'longest_receiver_interval_seconds': max(row['seconds'] for row in rows),
            'zero_byte_intervals': zeros, 'sender_retransmissions': result['sender']['retransmits'],
            'worst_exact60_lower_bound': exact_sixty_second_lower_bound(rows, duration),
            'sha256': {key: hashlib.sha256(raw).hexdigest() for key, raw in raw_files.items()},
            'scope': ('Exact 60-second windows start every second, plus an end-aligned window. The bound counts only '
                      'complete receiver intervals inside each window. Startup and zero intervals remain included.')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case')
    args = parser.parse_args()
    report = verify(args.case)
    encoded = json.dumps(report, indent=2) + '\n'
    (Path(__file__).resolve().parent / (args.case + '-tcp-verified.json')).write_text(encoded, encoding='utf-8')
    print(encoded, end='')
