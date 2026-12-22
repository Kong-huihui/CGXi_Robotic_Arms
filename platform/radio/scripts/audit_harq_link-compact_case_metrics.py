"""Read-only local compact comparisons after summarize_trace --compact and MAC parse."""
import argparse
import collections
import hashlib
import json
import re
from pathlib import Path

from correlate import read_trace


def transport_delta(result):
    before, after = (result['transport_' + side] for side in ('before', 'after'))
    radio, gtp = {}, {}
    for role in ('gnb', 'ue'):
        old, new = before[role], after[role]
        if old.get('greeting', {}).get('pid') != new.get('greeting', {}).get('pid') or 'ports' not in old or 'ports' not in new:
            radio[role] = {'error': 'Different modem PID or missing telemetry'}
            continue
        radio[role] = {}
        for port, item in old['ports'].items():
            if port not in new['ports']:
                radio[role][port] = {'error': 'Port absent after measurement'}
                continue
            a = item['stats']['/ethdev/stats']
            b = new['ports'][port]['stats']['/ethdev/stats']
            delta = {key: b[key] - a[key] for key in ('ipackets', 'opackets', 'imissed', 'ierrors', 'oerrors', 'rx_nombuf')}
            delta['counter_monotonic'] = all(value >= 0 for value in delta.values())
            radio[role][port] = delta
    for role in ('gnb', 'upf'):
        a, b = (side.get('gtp_udp', {}).get(role, {}) for side in (before, after))
        identity = ('pid', 'start_ticks', 'exe', 'netns')
        if not a or not b or any(a.get(k) != b.get(k) for k in identity):
            gtp[role] = {'error': 'Missing or changed GTP process identity'}
            continue
        old = {item['inode']: item for item in a['sockets']}
        new = {item['inode']: item for item in b['sockets']}
        gtp[role] = [{'inode': inode, 'local': item['local'],
                      'drops_delta': new[inode]['drops'] - item['drops'],
                      'rcvbuf_before': item['so_rcvbuf_bytes'], 'rcvbuf_after': new[inode]['so_rcvbuf_bytes']}
                     for inode, item in old.items() if inode in new]
        if set(old) != set(new):
            gtp[role] = {'error': 'Socket inode changed during measurement'}
    return {'radio': radio, 'gtp': gtp}


def analyze(case):
    root = Path(__file__).resolve().parents[1]
    logs = root / 'private_snapshots/recent' / case
    summary = json.loads((Path(__file__).parent / (case + '-summary.json')).read_text())
    mac = json.loads((root / 'audit_phy_feedback' / (case + '-steady-mac.json')).read_text())
    result = json.loads((root / 'evidence' / (case + '-tcp') / 'result.json').read_text())
    ue, _ = read_trace(logs / 'ue/radio.log', 'ue', summary['clock_offsets_host_ahead_seconds']['ue'])
    groups = collections.defaultdict(collections.Counter)
    phase = collections.defaultdict(collections.Counter)
    for row in ue:
        if row['tag'] != 2:
            continue
        key = (row['mcs'], row['tbs_bits'], row['segments'], row['rv'])
        groups[key]['n'] += 1
        groups[key]['crc_fail'] += row['crc'] == 0
        if row['rv'] != 0:
            continue
        slot = 'odd_slot0' if row['dl_s'] == 0 and row['dl_f'] % 2 else 'even_slot0' if row['dl_s'] == 0 else 'slot10' if row['dl_s'] == 10 else 'other'
        phase[(row['mcs'], row['tbs_bits'], slot)]['n'] += 1
        phase[(row['mcs'], row['tbs_bits'], slot)]['crc_fail'] += row['crc'] == 0
    text = (logs / 'ue/radio.log').read_text(encoding='utf8', errors='replace')
    late = [int(count) for count, delivered, listed in re.findall(
        r'discard NR PDU rcvd_count=(\d+), entity->rx_deliv (\d+),sdu_in_list (\d+)', text)
        if int(count) < int(delivered) and int(listed) == 0]
    report = {
        'case': case,
        'tcp': {k: result[k] for k in ('receiver_mbps', 'requested_seconds', 'streams', 'congestion')},
        'tcp_retransmits': result['sender'].get('retransmits'),
        'pdcp_late_records': len(late),
        'pdcp_unique_late_counts': len(set(late)),
        'transport_deltas': transport_delta(result),
        'harq_chain_counts': summary['counts'],
        'collector_accounting': summary['collector_accounting'],
        'first_transmission_mcs': summary['sampled_first_transmission_by_MCS'],
        'mcs_tbs_segments_rv': [dict(mcs=k[0], tbs_bits=k[1], segments=k[2], rv=k[3], **v)
                                for k, v in sorted(groups.items())],
        'mcs_tbs_phase_rv0': [dict(mcs=k[0], tbs_bits=k[1], phase=k[2], **v)
                            for k, v in sorted(phase.items())],
        'steady_mac': mac['steady_after_first5s'],
        'timing_by_class': {key: {field: value for field, value in data.items()
                                 if field.endswith('_us') or field in ('n', 'complete_for_timing')}
                            for key, data in summary['classes'].items()},
        'provenance': summary['provenance'],
        'limitations': ['Exact MCS/TBS grouping controls coding size, not RF or CPU state.',
                       'HARQ counters use deterministic sparse SFN sampling; proportions are not full-run BLER.',
                       'PDCP late count matching TCP retransmits is an association, not a unique end-to-end packet mapping.',
                       'In these one-RX-channel cases only UE bank0 is consumed. Undrained bank1 imissed is expected and is not an active SISO receive-drop count.',
                       'Steady MAC excludes first five active seconds, not exact TCP clock boundaries.'],
    }
    report['provenance']['compact_metrics_code_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    destination = Path(__file__).parent / (case + '-compact-metrics.json')
    destination.write_text(json.dumps(report, indent=2) + '\n', encoding='utf8')
    print(json.dumps({k: report[k] for k in ('case', 'tcp', 'tcp_retransmits', 'pdcp_late_records',
                                           'transport_deltas', 'harq_chain_counts', 'first_transmission_mcs', 'steady_mac')}))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cases', nargs='+')
    args = parser.parse_args()
    for name in args.cases:
        analyze(name)
