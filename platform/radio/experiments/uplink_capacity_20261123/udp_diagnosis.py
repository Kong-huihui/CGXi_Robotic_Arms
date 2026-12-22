"""Reconcile a single-flow uplink UDP diagnostic from independent iperf logs."""

import argparse
import hashlib
import ipaddress
import json
import math
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent.parent
PAYLOAD_BYTES = 1200
TIME_TOLERANCE = 0.005


def require(condition, message):
    if not condition:
        raise ValueError(message)


def near(left, right):
    return math.isclose(left, right, rel_tol=0, abs_tol=TIME_TOLERANCE)


def records(document, sender, label):
    rows = [item['sum'] for item in document['intervals']]
    require(rows and near(rows[0]['start'], 0), label + ' intervals lack an initial record')
    for row in rows:
        require(row['sender'] is sender and row['omitted'] is False, label + ' interval has wrong role or was omitted')
        require(row['end'] > row['start'] and near(row['seconds'], row['end'] - row['start']),
                label + ' interval duration mismatch')
        require(type(row['bytes']) is int and row['bytes'] >= 0 and row['bytes'] % PAYLOAD_BYTES == 0,
                label + ' byte count is not a whole fixed-size datagram count')
        require(type(row['packets']) is int and row['packets'] >= 0, label + ' interval packet count is invalid')
    require(all(near(a['end'], b['start']) for a, b in zip(rows, rows[1:])), label + ' intervals have gaps or overlap')
    return rows


def reconcile(client, server, requested_seconds, offered_mbps):
    for label, document in (('client', client), ('server', server)):
        require(not document.get('error'), label + ' recorded an iperf error')
        settings = document['start']['test_start']
        expected = {'protocol': 'UDP', 'num_streams': 1, 'reverse': 0,
                    'duration': requested_seconds, 'blksize': PAYLOAD_BYTES, 'omit': 0}
        require(all(settings.get(k) == v for k, v in expected.items()) and settings.get('bidir', 0) == 0,
                label + ' settings do not match the requested UDP diagnostic')
        require(len(document['start']['connected']) == 1, label + ' log does not identify a unique data connection')
    require(client['start']['test_start']['target_bitrate'] == offered_mbps * 1_000_000,
            'Client offered rate does not match this diagnostic')
    c_socket, = client['start']['connected']
    s_socket, = server['start']['connected']
    for key in ('host', 'port'):
        require(c_socket['local_' + key] == s_socket['remote_' + key]
                and c_socket['remote_' + key] == s_socket['local_' + key], 'Client and server data connections differ')
    require(ipaddress.ip_address(c_socket['local_host']) in ipaddress.ip_network('10.45.0.0/24')
            and s_socket['local_host'] == '10.45.0.1' and c_socket['local_host'] != s_socket['local_host'],
            'Logs are not bound to distinct expected user-plane addresses')

    rx_rows = records(server, False, 'server')
    tx_rows = records(client, True, 'client')
    rx_bytes = sum(row['bytes'] for row in rx_rows)
    rx_packets_observed = sum(row['packets'] for row in rx_rows)
    require(all(type(row['lost_packets']) is int for row in rx_rows), 'Invalid server interval loss counters')
    lost = sum(row['lost_packets'] for row in rx_rows)
    tx_bytes = sum(row['bytes'] for row in tx_rows)
    tx_packets = sum(row['packets'] for row in tx_rows)
    require(0 <= lost < rx_packets_observed and rx_bytes == (rx_packets_observed - lost) * PAYLOAD_BYTES,
            'Actual receiver bytes do not match packet and loss counters')
    require(tx_packets == rx_packets_observed and tx_bytes == tx_packets * PAYLOAD_BYTES,
            'Sender packet totals differ from receiver sequence accounting')

    sender = client['end']['sum_sent']
    peer = client['end']['sum_received']
    raw = server['end'].get('sum_received') or server['end']['sum']
    require(sender['sender'] is True and peer['sender'] is raw['sender'] is False, 'Final sender/receiver roles differ')
    require(sender['bytes'] == tx_bytes and sender['packets'] == tx_packets, 'Sender interval and final counters differ')
    require(raw['packets'] == peer['packets'] == rx_packets_observed and raw['lost_packets'] == lost,
            'Receiver interval packet/loss counts differ from the final server record')
    require(math.isclose(raw['lost_percent'], 100 * lost / rx_packets_observed, rel_tol=1e-9, abs_tol=1e-9),
            'Receiver final loss percentage disagrees with the packet counters')
    require(peer['bytes'] == rx_bytes, 'Receiver interval bytes do not match the client copy of received bytes')

    server_version = server['start']['version']
    old_server_zero_bytes = raw['bytes'] == 0 and raw['bits_per_second'] == 0
    known_old_server = bool(re.match(r'^iperf 3\.9(?:\b|\+)', server_version))
    require(raw['bytes'] == rx_bytes or (old_server_zero_bytes and known_old_server),
            'Final server receiver bytes have an unknown discrepancy')
    client_loss_undercount = peer['lost_packets'] != lost or not math.isclose(
        peer['lost_percent'], raw['lost_percent'], rel_tol=1e-9, abs_tol=1e-9)
    require(not client_loss_undercount or (known_old_server and old_server_zero_bytes
                and lost > 0 and peer['lost_packets'] == 0 and peer['lost_percent'] == 0),
            'Client receiver loss has an unknown discrepancy')

    server_start = rx_rows[0]['start']
    server_end = rx_rows[-1]['end']
    receiver_seconds = server_end - server_start
    sender_seconds = tx_rows[-1]['end'] - tx_rows[0]['start']
    for summary in (raw, peer):
        require(near(summary['start'], server_start) and near(summary['end'], server_end)
                and near(summary['seconds'], receiver_seconds), 'Receiver window summary differs from interval endpoints')
    require(near(sender['seconds'], sender_seconds) and near(sender['start'], tx_rows[0]['start'])
            and near(sender['end'], tx_rows[-1]['end']) and requested_seconds - 0.5 <= sender_seconds <= requested_seconds + 2,
            'Sender window differs from the requested duration or its intervals')
    bps = 8 * rx_bytes / receiver_seconds
    require(math.isclose(peer['bits_per_second'], bps, rel_tol=1e-6), 'Peer receiver throughput does not match real receiver counters')
    require(old_server_zero_bytes or math.isclose(raw['bits_per_second'], bps, rel_tol=1e-6),
            'Server final throughput does not match real receiver counters')
    require(math.isclose(sender['bits_per_second'], 8 * tx_bytes / sender_seconds, rel_tol=1e-6),
            'Reported sender throughput does not match sender interval counters')
    return {
        'protocol': 'UDP', 'direction': 'ul', 'streams': 1, 'payload_bytes': PAYLOAD_BYTES,
        'diagnostic_only': True, 'capacity_accepted': False,
        'requested_seconds': requested_seconds, 'offered_mbps': offered_mbps,
        'receiver_duration_within_requested_tolerance': requested_seconds - 0.5 <= receiver_seconds <= requested_seconds + 2,
        'receiver_duration_minus_sender_seconds': receiver_seconds - sender_seconds,
        'sender': {'bytes': tx_bytes, 'seconds': sender_seconds, 'packets': tx_packets,
                   'actual_sent_mbps': 8 * tx_bytes / sender_seconds / 1_000_000},
        'receiver': {'bytes': rx_bytes, 'seconds': receiver_seconds, 'receiver_mbps': bps / 1_000_000,
                     'packets': rx_packets_observed, 'delivered_packets': rx_bytes // PAYLOAD_BYTES,
                     'lost_packets': lost, 'lost_percent': 100 * lost / rx_packets_observed,
                     'interval_count': len(rx_rows), 'zero_receive_intervals': sum(row['bytes'] == 0 for row in rx_rows)},
        'counter_provenance': {
            'server_version': server_version, 'client_version': client['start']['version'],
            'server_final_bytes': raw['bytes'], 'server_final_lost_packets': raw['lost_packets'],
            'client_reported_received_bytes': peer['bytes'], 'client_reported_lost_packets': peer['lost_packets'],
            'recognized_iperf_3_9_server_zero_final_bytes': known_old_server and old_server_zero_bytes,
            'client_false_zero_loss_rejected': client_loss_undercount,
            'method': 'Sum independent server receiver intervals and reconcile against both hosts’ final counters.',
        },
        'scope': 'UDP offered-load diagnostic using measured receiver payload and loss. Established acceptance output is unchanged.',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', help='Experiment name without the -udp suffix')
    parser.add_argument('--seconds', type=int, required=True)
    parser.add_argument('--offered-mbps', type=int, required=True)
    args = parser.parse_args()
    require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}', args.case), 'Invalid experiment name')
    require(1 <= args.seconds <= 3600 and 1 <= args.offered_mbps <= 300, 'Invalid duration or offered rate')
    folder = ROOT / 'evidence' / (args.case + '-udp')
    inputs = {name: (folder / name).read_bytes() for name in ('client.json', 'server.json')}
    result = reconcile(json.loads(inputs['client.json']), json.loads(inputs['server.json']), args.seconds, args.offered_mbps)
    result.update(case=args.case, source_sha256={name: hashlib.sha256(raw).hexdigest() for name, raw in inputs.items()})
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
