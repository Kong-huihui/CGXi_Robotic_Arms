"""Local sanitized failure analysis. No SSH, RF, payload export or mutation."""
from pathlib import Path
import collections, hashlib, json, re

ROOT = Path(__file__).resolve().parents[1]
U = ROOT / 'private_snapshots/recent/service231/ue'
G = ROOT / 'private_snapshots/recent/service231-g3/gnb'
outcome = json.loads((ROOT / 'evidence/service231-control/outcome.json').read_text())
measurement = json.loads((ROOT / 'evidence/service231-tcp/result.json').read_text())
start = measurement['started_unix']
offset = {r: outcome['pre_rf_clock_calibration'][r]['selected']['host_ahead_seconds'] for r in ('gnb', 'ue')}
ack_re = re.compile(r'ack_sn \((\d+)\) not valid \(tx_next_ack (\d+) tx_next (\d+)\)')
ansi = re.compile(r'\x1b\[[0-9;]*m')
events, invalid, crc_windows, counters = [], [], collections.defaultdict(collections.Counter), collections.Counter()
last_harq = None
for number, line in enumerate((U / 'radio.log').open(encoding='utf8', errors='replace'), 1):
    line = ansi.sub('', line)
    wall = re.search(r'wall_ns=(\d+)', line)
    if wall:
        last_harq = int(wall[1]) / 1e9
    m = ack_re.search(line)
    if m:
        invalid.append({'line': number, 'ack_sn': int(m[1]), 'tx_next_ack': int(m[2]), 'tx_next': int(m[3]),
                        'preceding_HARQ_wall_s': last_harq,
                        'approx_command_relative_s': last_harq - offset['ue'] - start if last_harq else None})
    for key, pattern in {
        'rlc_max_retx': r'\[RLC\]\s+max RETX reached on DRB (\d+)',
        'rrc_received_max_retx': r'Received indication that RLC reached max retransmissions',
        'resync_search': r'Starting re-sync detection for target Nid_cell (\d+)',
        'got_sync': r'Got synch: hw_slot_offset (\d+), carrier off (-?\d+) Hz',
        'rx_resync': r'Resynchronizing RX by (\d+) samples',
        'srb1_reestablished': r'\[PDCP\]\s+SRB 1 re-established',
        'received_true_reestablishment': r'\[NR_RRC\].*Received RRCReestablishment\s*$',
        'fallback_rrc_setup': r'Recived RRCSetup in response to RRCReestablishment request',
        'control_failure': r'DPDKRF_UE_CONTROL_FAILURE',
        'sync_private_gain': r'DPDKRF_UE_SYNC_IQ_GAIN gain=(\d+) samples=(\d+) clipped_components=(\d+)',
    }.items():
        match = re.search(pattern, line)
        if match:
            counters[key] += 1
            if number >= 2010000:
                events.append({'line': number, 'kind': key, 'values': [int(v) for v in match.groups()],
                               'nearest_preceding_harq_relative_s': last_harq - offset['ue'] - start if last_harq else None})
    if 'discard NR PDU rcvd_count=' in line:
        counters['pdcp_late_discard'] += 1
        if last_harq is not None:
            t = last_harq - offset['ue'] - start
            for lo, hi in ((1600, 1635), (1635, 1665), (1665, 1670)):
                if lo <= t < hi:
                    crc_windows[f'{lo}-{hi}']['pdcp_late_nearby_emission'] += 1
    if 'HARQ_LINK site=UE_CRC ' in line:
        values = dict(re.findall(r'(\w+)=(-?\d+)', line))
        t = int(values['wall_ns']) / 1e9 - offset['ue'] - start
        for lo, hi in ((1600, 1635), (1635, 1665), (1665, 1670)):
            if lo <= t < hi:
                key = f'{lo}-{hi}'
                crc_windows[key]['sampled_crc_ok' if int(values['crc']) else 'sampled_crc_fail'] += 1
                if int(values['rv']) == 0:
                    crc_windows[key]['sampled_rv0_ok' if int(values['crc']) else 'sampled_rv0_fail'] += 1

gnb_rows, malformed = [], []
last_harq = None
for number, line in enumerate((G / 'radio.log').open(encoding='utf8', errors='replace'), 1):
    line = ansi.sub('', line)
    wall = re.search(r'wall_ns=(\d+)', line)
    if wall:
        last_harq = int(wall[1]) / 1e9
    t = last_harq - offset['gnb'] - start if last_harq else None
    if any(s in line for s in ('Invalid PDU in ', 'received unknown MAC header')):
        m = re.search(r'(?:Invalid PDU in |\[)(\d+)\.(\d+)', line)
        malformed.append({'line': number, 'nearby_HARQ_relative_s': t,
                          'frame_slot': list(map(int, m.groups())) if m else None,
                          'class': 'unknown_MAC_LCID' if 'unknown MAC header' in line else 'invalid_MAC_length',
                          'lcid': int(re.search(r'LCID = 0x([0-9a-fA-F]+)', line)[1], 16) if 'unknown MAC header' in line else None})
    if t is None or not 1628 <= t <= 1666.5:
        continue
    for kind in ('ulsch', 'dlsch'):
        m = re.search(kind + r'_rounds (\d+)/(\d+)/(\d+)/(\d+), ' + kind + r'_errors (\d+).*?goodput ([.\d]+) Mbps', line)
        if m:
            dtx = re.search(r'(?:ulsch_DTX|pucch0_DTX) (\d+)', line)
            gnb_rows.append({'line': number, 'approx_command_relative_s': t, 'kind': kind,
                             'rounds': list(map(int, m.groups()[:4])), 'terminal_errors': int(m[5]),
                             'dtx': int(dtx[1]) if dtx else None, 'reported_goodput_Mbps': float(m[6])})

stuck = [x for x in invalid if x['ack_sn'] == 1017 and x['tx_next_ack'] == 197592]
assert len(stuck) == 1682
report = {
    'case': 'service231', 'scope': 'Collected local logs; no host access/RF/source change.',
    'measurement': {k: measurement.get(k) for k in ('requested_seconds', 'client_exit', 'full_window', 'receiver_mbps', 'error')},
    'UE_exit': json.loads((U / 'session.json').read_text()),
    'UE_identity_monitor': json.loads((U / 'continuity-memory-summary.json').read_text()),
    'gnb_g3_exit': json.loads((G / 'session.json').read_text()),
    'event_counts_all_session': dict(counters), 'terminal_event_order': events,
    'invalid_RLC_STATUS': {'total': len(invalid), 'terminal_fixed_ACK_records': len(stuck),
                           'first_fixed': stuck[0], 'last_fixed': stuck[-1],
                           'preceding_3_occurrences': invalid[invalid.index(stuck[0])-3:invalid.index(stuck[0])],
                           'TX_next_advance_while_TX_next_ack_fixed': stuck[-1]['tx_next'] - stuck[0]['tx_next'],
                           'interpretation': 'UE rejected ACK_SN outside its transmit window. This is STATUS for uplink RLC; it does not mean UE rejected a downlink data SN.'},
    'gnb_malformed_MAC_records': malformed,
    'gnb_periodic_near_failure': gnb_rows,
    'sparse_PHY_and_PDCP_near_failure': dict(crc_windows),
    'conclusions': [
        'The directly logged trigger of spontaneous reestablishment was DRB1 maximum RLC retransmissions, not a proven T310 expiry.',
        '1682 repeated rejected ACK_SN=1017 reports with TX_Next_Ack fixed197592 preceded this trigger by roughly30 seconds of same-TU neighboring HARQ time.',
        'gNB reported an unknown UL MAC LCID3 near the start of that repeated-ACK episode. This temporal association is not a captured malformed RLC PDU or proof of its origin.',
        'UL goodput and downlink CRC successes continued during the fixed-ACK episode; terminal UL error72 and DTX353 remained constant in the sampled periodic rows until resynchronization.',
        'After max-RETX, UE performed resynchronization/RA and received a true RRCReestablishment (not the prior no-context RRCSetup fallback), then the radio process exited with SIGSEGV.',
        'The long main window failed. A cleanup-completed status or nonzero aggregate received bytes must not turn it into a valid1800-second performance result.'
    ],
    'unresolved': ['No actual RLC STATUS/data PDU bytes or receiver-window snapshot were captured; generation, corruption, stale context and wrong-bearer routing are not distinguished.',
                   'CRC logs are sampled, not every PDSCH. HARQ static clock calibration and asynchronous log ordering only provide approximate timing for otherwise untimestamped lines.',
                   'The first spontaneous resync private IQ gain operation clipped3678 components; this occurred after the RLC-trigger event and is not proof of the preceding stall cause.',
                   'Crash instruction and memory cause require the independent core/source audit.'],
    'provenance': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in
        (U/'radio.log', U/'session.json', U/'continuity-memory-summary.json', G/'radio.log', G/'session.json',
         ROOT/'evidence/service231-tcp/result.json', ROOT/'evidence/service231-control/outcome.json')}
}
output = ROOT / 'audit_validity_20261114/service231-rlc-failure-chain.json'
output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf8')
print(json.dumps({'report': str(output), 'sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                  'counts': report['event_counts_all_session'], 'sparse_windows': report['sparse_PHY_and_PDCP_near_failure'],
                  'terminal_events': report['terminal_event_order'], 'malformed_nearby': [x for x in malformed if x['nearby_HARQ_relative_s'] and x['nearby_HARQ_relative_s'] > 1600]}, indent=2))
