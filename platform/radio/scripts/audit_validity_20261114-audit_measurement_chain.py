"""Local-only endpoint/route/accounting audit; no SSH, RF or production edits."""
from pathlib import Path
import copy, datetime, hashlib, json, math

R = Path(__file__).resolve().parents[1]

def load(p):
    return json.loads(p.read_text(encoding='utf8'))

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def verify_pair(client, server, *, direction, seconds, streams, ue_ip, server_ip, port):
    """Verify actual endpoint metadata, not caller-supplied result labels alone."""
    assert direction in ('dl', 'ul') and streams == 1
    assert not client.get('error') and not server.get('error')
    for data in (client, server):
        test = data['start']['test_start']
        assert test['protocol'] == 'TCP' and test['num_streams'] == streams
        assert test['duration'] == seconds and test['omit'] == 0
        assert test['reverse'] == (1 if direction == 'dl' else 0)
        assert test.get('bidir', 0) == 0
        assert len(data['start']['connected']) == streams
    assert client['start'].get('cookie') and client['start']['cookie'] == server['start'].get('cookie')
    c = client['start']['connected'][0]
    s = server['start']['connected'][0]
    assert c['local_host'] == ue_ip and c['remote_host'] == server_ip and c['remote_port'] == port
    assert (c['local_host'], c['local_port'], c['remote_host'], c['remote_port']) == (
        s['remote_host'], s['remote_port'], s['local_host'], s['local_port'])
    receiver_doc = client if direction == 'dl' else server
    sender_doc = server if direction == 'dl' else client
    rx = receiver_doc['end']['sum_received']
    tx = sender_doc['end']['sum_sent']
    assert rx['sender'] is False and tx['sender'] is True
    assert type(rx['bytes']) is int and rx['bytes'] > 0
    assert math.isfinite(rx['seconds']) and seconds - .5 <= rx['seconds'] <= seconds + 2
    assert 0 <= rx['start'] < rx['end'] and abs(rx['end'] - rx['start'] - rx['seconds']) < .001
    recomputed = rx['bytes'] * 8 / rx['seconds']
    assert math.isclose(recomputed, rx['bits_per_second'], rel_tol=1e-10)
    intervals = receiver_doc['intervals']
    interval_bytes = sum(x['sum']['bytes'] for x in intervals)
    return {'direction': direction, 'protocol': 'TCP', 'streams': streams, 'omit_seconds': 0,
            'same_test_cookie': True, 'reciprocal_endpoint_tuple': True,
            'ue_endpoint': ue_ip, 'server_endpoint': server_ip, 'server_port': port,
            'receiver_role': 'UE client' if direction == 'dl' else 'UPF-side server',
            'receiver_bytes': rx['bytes'], 'receiver_seconds': rx['seconds'],
            'receiver_mbps_recomputed': recomputed / 1e6,
            'sender_retransmits': tx.get('retransmits'),
            'sender_cc': sender_doc['end'].get('sender_tcp_congestion'),
            'receiver_interval_count': len(intervals), 'receiver_interval_bytes': interval_bytes,
            'receiver_end_minus_interval_bytes': rx['bytes'] - interval_bytes,
            'interval_accounting_note': 'End receiver counter is authoritative for aggregate goodput. Any residual is disclosed and is not assigned to invented one-second intervals.',
            'sender_bytes_minus_receiver_bytes': tx['bytes'] - rx['bytes']}

current = {}
for case in ('long170', 'long202', 'cap18224', 'uliter225', 'bbr226', 'timer227'):
    base = R / 'evidence' / (case + '-tcp')
    result, client, server = (load(base / name) for name in ('result.json', 'client.json', 'server.json'))
    proof = verify_pair(client, server, direction=result['direction'], seconds=result['requested_seconds'],
                        streams=result['streams'], ue_ip=result['ue_ip'], server_ip='10.45.0.1', port=55231)
    assert result['receiver'] == client['end']['sum_received']
    assert result['client_exit'] == 0 and result.get('error') is None and result['full_window'] is True
    assert math.isclose(result['receiver_mbps'], proof['receiver_mbps_recomputed'], rel_tol=1e-10)
    assert result['ue_route'][0]['dev'] == 'oaitun_ue1' and result['gnb_route'][0]['dev'] == 'ogstun'
    proof['saved_result_matches_actual_receiver'] = True
    proof['saved_routes'] = {'ue': result['ue_route'], 'gnb': result['gnb_route']}
    proof['server_source'] = result['server_source']
    namespaces = []
    for phase in ('transport_before', 'transport_after'):
        gtp = result[phase]['gtp_udp']
        assert gtp['status'] == 'ok' and gtp['read_only'] is True
        assert gtp['gnb']['netns'] == gtp['upf']['netns']
        assert gtp['gnb']['sockets'][0]['local'] == ['127.0.0.1', 2152]
        assert gtp['upf']['sockets'][0]['local'] == ['127.0.0.7', 2152]
        namespaces.append({'phase': phase, 'gnb_upf_same_netns': True,
                           'gnb_gtp_local': gtp['gnb']['sockets'][0]['local'],
                           'upf_gtp_local': gtp['upf']['sockets'][0]['local']})
    proof['live_gtp_namespace_evidence'] = namespaces
    proof['same_radio_generations_at_endpoints'] = {}
    for role in ('gnb', 'ue'):
        before = result['transport_before']['radio_threads'][role]
        after = result['transport_after']['radio_threads'][role]
        keys = ('pid', 'process_start_ticks', 'exe_sha256', 'boot_id', 'case')
        assert all(before[k] == after[k] for k in keys)
        proof['same_radio_generations_at_endpoints'][role] = {k: before[k] for k in ('pid', 'process_start_ticks', 'exe_sha256', 'case')}
    proof['evidence_sha256'] = {str((base / name).relative_to(R)): digest(base / name) for name in ('result.json', 'client.json', 'server.json')}
    current[case] = proof

supplier = {}
for case in ('tcp_dl_1', 'tcp_dl_2', 'tcp_ul_1', 'tcp_ul_2'):
    base = R / 'evidence/supplier-20261103'
    meta, client, server = (load(base / (case + suffix)) for suffix in ('_meta.json', '_client.json', '_server.json'))
    proof = verify_pair(client, server, direction=meta['direction'], seconds=meta['duration'], streams=meta['parallel'],
                        ue_ip=meta['ue_ip'], server_ip='192.169.0.1', port=55201)
    assert meta['route'][0]['dev'] == 'oaitun_ue1'
    assert meta['client_command'].split()[:5] == ['iperf3', '-c', '192.169.0.1', '-B', '192.169.0.3']
    assert meta['server_command'].startswith('docker exec oiwireless-upf timeout ')
    proof['saved_UE_route_device'] = 'oaitun_ue1'
    proof['saved_server_execution_location'] = 'oiwireless-upf container'
    proof['rate_metadata_caveat'] = 'Generic meta.rate=100M is not a TCP limit: actual saved command has no -b and received bytes/seconds determine the rate.'
    proof['historical_limit'] = 'Saved commands/route and paired endpoint JSON; not a new live namespace/socket attestation or complete contemporaneous radio/config/encryption proof.'
    proof['evidence_sha256'] = {str((base / (case + s)).relative_to(R)): digest(base / (case + s)) for s in ('_meta.json', '_client.json', '_server.json')}
    supplier[case] = proof

recovery = load(R / 'evidence/long202-recovery/result.json')
recovery_proof = []
for row in recovery['cycles']:
    security = row['security_after_recovery']
    assert row['passed'] and row['before_probe']['received'] == 2 and row['outage_probe']['received'] == 0
    assert security['state_verified'] and security['observed']['processed_ciphering'] == 'nea2'
    assert security['observed']['processed_integrity'] == 'nia2'
    recovery_proof.append({'index': row['index'], 'before_tun_ping_received': row['before_probe']['received'],
        'outage_tun_ping_received': row['outage_probe']['received'], 'outage_tun_ping_transmitted': row['outage_probe']['transmitted'],
        'actual_gnb_stopped_seconds': row['actual_off_seconds'], 'recovery_wall_seconds': row['recovery_wall_seconds'],
        'fresh_security_processing_verified': True, 'observed_ciphering': 'nea2', 'observed_integrity_algorithm': 'nia2',
        'fresh_DRB1_reordering_ms': row['pdcp_after_recovery']['observed_ms'],
        'security_from_byte': security['since_byte'], 'security_to_byte': security['scanned_to_byte']})

# Negative forensic fixtures: ensure wrong endpoint/side/window cannot be accepted by this audit.
base = R / 'evidence/timer227-tcp'
client, server = load(base / 'client.json'), load(base / 'server.json')
negatives = []
mutations = {
    'wrong_direction': lambda c, s: c['start']['test_start'].update(reverse=0),
    'four_streams_mislabeled_one': lambda c, s: c['start']['test_start'].update(num_streams=4),
    'omit_window': lambda c, s: c['start']['test_start'].update(omit=10),
    'wrong_peer': lambda c, s: s['start']['connected'][0].update(remote_host='192.0.2.1'),
    'mismatched_cookie': lambda c, s: s['start'].update(cookie='different'),
    'sender_counter_used_as_receiver': lambda c, s: c['end']['sum_received'].update(sender=True),
    'partial_receiver_window': lambda c, s: c['end']['sum_received'].update(seconds=20),
    'inflated_rate': lambda c, s: c['end']['sum_received'].update(bits_per_second=1e9),
}
for name, mutate in mutations.items():
    c, s = copy.deepcopy(client), copy.deepcopy(server)
    mutate(c, s)
    try:
        verify_pair(c, s, direction='dl', seconds=60, streams=1, ue_ip='10.45.0.44', server_ip='10.45.0.1', port=55231)
    except AssertionError:
        negatives.append({'name': name, 'rejected': True})
    else:
        raise AssertionError('Accepted negative fixture: ' + name)

source_paths = ['measure_throughput.py', 'run_controlled_case.py', 'run_communication_profile.py', 'recovery_probe.py',
                'audit_timing/gtp_socket_snapshot.py', 'audit_validity_20261114/ue_security_observation.py',
                'audit_validity_20261114/analyze_service_window.py', 'audit_validity_20261114/core-rate-limit-independent-audit-20261116.json']
report = {
    'schema': 1, 'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'scope': 'Local source and archived evidence audit. No SSH, RF, new packet capture, measurement mutation, or root-script edit.',
    'current_closed_cases': current, 'supplier_archived_cases': supplier,
    'measurement_chain': [
        'Local controller uses SSH command execution for orchestration/output, not an iperf port-forward. The application runs separately on owned UE and gNB hosts.',
        'UE iperf binds its observed oaitun_ue1 IPv4 address. A source-specific route query must select oaitun_ue1 toward10.45.0.1. gNB source10.45.0.1 route to the UE must selectogstun.',
        'The gNB-side server binds10.45.0.1:55231 and runs a single one-off bounded test. ForDL the UE client uses-R so the server sends; client end.sum_received is selected. UL omits-R and usesserver end.sum_received.',
        'The current UPF container uses host networking; actual gNB/UPF GTP sockets share that namespace at127.0.0.1/.7:2152. Local N3 loopback is the legitimate core-to-gNB segment; it does not by itself carry the UE host endpoint around the radio.',
        'Registered real DPDKRF radio manifests, actual radio-process hashes and genuine HARQ/CRC/PDCP activity corroborate the radio path. Observed outage loss on the explicitly bound UE TUN gives an independent path-dependence check.'
    ],
    'completed_outage_path_dependence': {'case': 'long202', 'probe_command': 'ping -n -I oaitun_ue1 -c2 -W1 -w3 10.45.0.1', 'cycles': recovery_proof,
                                       'evidence_sha256': digest(R / 'evidence/long202-recovery/result.json')},
    'configured_vs_observed_security': {
        'configured': 'NEA2 preference andDRB ciphering configuration are intent, not sole proof of application.',
        'observed': 'Closed recovery cycles freshly receive/process SecurityModeCommand selectingNEA2/NIA2 and encode matchingSecurityModeComplete after the pre-outage byte cursor. PID/start/log inode gates bind the receiving process. FreshDRB1 timer configuration is separately decoded.',
        'source_link': 'Audited PDCP source set_security selectsNEA2 init/cipher/decipher when algorithm2, and transmit/receive payload paths call those functions whenhas_ciphering. This corroborates intended implementation; no runtime cipher known-answer or encrypted-air packet comparison was collected.',
        'not_claimed': 'NIA2 observed in RRC security does not proveDRB user-plane integrity enabled. LocalSecurityModeComplete encoding is not a direct proof of peer receipt. Historicalvendor selected algorithms remain incompletely documented.'},
    'anti_shortcut_evidence_boundary': {
        'positive': 'No management-address iperf endpoint, no rfsim/noS1 argument in inspected real-radio manifests, no forwarding command in the measurement launcher, and routing plus outage evidence support actualNR user-plane delivery.',
        'not_collected': ['Continuous iperf-process netns-inode attestation on bothhosts', 'Packet-by-packet TUN/GTP/air-to-TCP correlation', 'Exhaustive proof excluding a malicious external route/BPF redirection', 'Calibrated over-air RF test or third-party measurement attestation'],
        'safe_statement': 'The archived evidence is consistent with and strongly supports actual single-streamNR user-planeTCP receivergoodput; no evidence of a wired/VPN bypass or fabricated rate was found. It is not cryptographic proof against every possible hidden network change.'},
    'full_window_and_continuity_boundary': 'Aggregategoodput uses actual final receiverbytes/seconds, independently recomputed here. Existing long-profile gate also bindsP1/omit0/reverse, clocks, PIDgenerations and sampledmonitor coverage. No zero-byte1s interval and5s process continuity do not prove absence of shorter interruption, deadline misses, or packet loss. Partial/error cases remain failed and are not spliced into full windows.',
    'supplier_interpretation': 'Archived194.089/200.976Mbps results are real pairedJSON TCP/P1/reverse30s receiver results withsavedoaitunroute andUPF-container command, not a manualclaim or offeredUDP rate. Security/RF/hardware-state comparability remains weaker than current sealed evidence; do not claim same-condition recovery of200Mbps.',
    'active_case': {'case': 'service231', 'status': 'in_progress_not_audited_as_completed',
                    'note': 'Current script and closed-case evidence reviewed while this case runs. Its final receiver, cleanup, all recovery cycles and continuity must be checked aftercompletion; no result or pass is inferred now.'},
    'negative_fixtures': negatives,
    'source_sha256': {p: digest(R / p) for p in source_paths}
}
out = R / 'audit_validity_20261114/measurement-chain-validity-20261116.json'
out.write_text(json.dumps(report, indent=2) + '\n', encoding='utf8')
print(json.dumps({'path': str(out), 'sha256': digest(out), 'closed_current_cases': len(current), 'supplier_cases': len(supplier), 'negative_fixtures': len(negatives), 'active_case_complete_claim': False}))
