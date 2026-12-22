"""Local, sanitized comparison. It neither opens SSH nor operates radios."""
from pathlib import Path
import collections, hashlib, json, re, statistics, sys

R = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(R / 'audit_harq_link'))
from correlate import read_trace

cases = {}
for case in ('chest223', 'cap18224', 'uliter225', 'bbr226', 'timer227'):
    raw = R / 'private_snapshots/recent' / case
    evidence = R / 'evidence' / f'{case}-tcp'
    result = json.loads((evidence / 'result.json').read_text())
    server = json.loads((evidence / 'server.json').read_text())
    g = json.loads((raw / 'gnb/manifest.json').read_text())
    u = json.loads((raw / 'ue/manifest.json').read_text())
    ul = (raw / 'ue/radio.log').read_text(encoding='utf8', errors='replace')
    gl = (raw / 'gnb/radio.log').read_text(encoding='utf8', errors='replace')
    streams = [s for interval in server['intervals'] for s in interval['streams'] if s.get('sender')]
    groups = collections.defaultdict(list)
    for count, deliv in re.findall(r'discard NR PDU rcvd_count=(\d+), entity->rx_deliv (\d+)', ul):
        groups[int(deliv)].append(int(count))
    traces, status = read_trace(raw / 'ue/radio.log', 'ue', 0)
    crc = [x for x in traces if x.get('tag') == 2]
    geometry = collections.defaultdict(lambda: {'ok': 0, 'fail': 0})
    for x in crc:
        k = (x.get('mcs'), x.get('tbs_bits'), x.get('rv'))
        geometry[k]['ok' if x['crc'] else 'fail'] += 1
    final = json.loads((raw / 'gnb/ul-outcome-final.json').read_text())
    round0 = [b for b in final['buckets'] if b['window'] == 'after5000' and b['round'] == 0]
    odd19 = next(b for b in round0 if b['parity'] == 1 and b['slot'] == 19)
    all_round0 = {k: sum(b[k] for b in round0) for k in ('ok', 'fail', 'dtx')}
    pat = r'ulsch_rounds (\d+)/(\d+)/(\d+)/(\d+).*?BLER ([.\d]+) MCS \((\d+)\) (\d+).*?NPRB (\d+) SNR ([-.\d]+).*?goodput ([.\d]+) Mbps'
    periodic = [m.groups() for m in re.finditer(pat, gl) if int(m[1]) > 5000]
    item = {
        'receiver_mbps': result['receiver_mbps'], 'full_window': result['full_window'],
        'requested_seconds': result['requested_seconds'], 'CC': server['end'].get('sender_tcp_congestion'),
        'DL_cap': g['experiment_options']['dl_max_mcs'],
        'gnb_chest_freq': g['experiment_options'].get('gnb_chest_freq', 0),
        'gnb_ldpc_iterations': g['experiment_options'].get('gnb_ldpc_iterations', 8),
        'pdcp_reordering_ms': g['experiment_options']['pdcp_reordering_ms'],
        'UE_FO_enabled': u['env'].get('OAI_FO_PHASE_CONTINUOUS') == '1',
        'UL_lower_band_only': g['experiment_options'].get('ul_lower_band_only'),
        'initial_CFO_Hz': [int(x) for x in re.findall(r'carrier off (-?\d+) Hz', ul)],
        'TCP': {'retransmits': sum(x['retransmits'] for x in streams),
                'intervals_with_retransmit': sum(x['retransmits'] > 0 for x in streams),
                'intervals': len(streams), 'max_retransmits_per_interval': max(x['retransmits'] for x in streams),
                'cwnd_median_bytes': statistics.median(x['snd_cwnd'] for x in streams),
                'rtt_median_us': statistics.median(x['rtt'] for x in streams),
                'rtt_max_us': max(x['rtt'] for x in streams)},
        'PDCP_all_session': {'records': sum(map(len, groups.values())),
                'unique_COUNT': len({x for values in groups.values() for x in values}),
                'rx_deliv_groups': len(groups),
                'group_size_histogram': dict(collections.Counter(len(x) for x in groups.values()))},
        'UE_CRC_sampled_all_session': {'records': len(crc), 'failed': sum(not x['crc'] for x in crc),
                'by_mcs_tbs_rv': [{'mcs': k[0], 'tbs_bits': k[1], 'rv': k[2], **v} for k, v in sorted(geometry.items())],
                'trace_status': status},
        'UL_after5000': {'all_round0': all_round0, 'odd19_round0': odd19,
                'all_rounds': final['totals']['after5000'],
                'note': 'These are diagnostic lifetime-after5000 aggregates, not exact TCP-window counters; dtx is a subset of fail.'},
        'UL_periodic_after5000': {'MCS_histogram': dict(collections.Counter(x[6] for x in periodic)),
                'goodput_mean_mbps': statistics.mean(float(x[9]) for x in periodic) if periodic else None,
                'BLER_median': statistics.median(float(x[4]) for x in periodic) if periodic else None},
        'source_sha256': {str(p.relative_to(R)): hashlib.sha256(p.read_bytes()).hexdigest() for p in
                [evidence / 'result.json', evidence / 'server.json', raw / 'gnb/manifest.json', raw / 'ue/manifest.json', raw / 'gnb/ul-outcome-final.json', raw / 'ue/radio.log']},
    }
    cases[case] = item

report = {'scope': 'Local sanitized evidence only; no radio/SSH/config changes. TCP intervals are actual measured sender windows. PDCP and sparse CRC records cover complete sessions.',
          'cases': cases,
          'limitations': ['Selected sparse CRC failures are not all PDSCH attempts or all DCI opportunities.',
                          'COUNT groups are not timestamped gap-age measurements and have no captured TCP-sequence/RLC-SN mapping.',
                          'Sequential cases are not randomized repeats; propagation and startup states may differ.',
                          'PDCP200 trades up to100ms additional reordering wait against potential late delivery; lower retransmission or throughput causation is not presumed.']}
out = R / 'audit_validity_20261114/223-227-transport-ul-pdcp-comparison.json'
out.write_text(json.dumps(report, indent=2) + '\n', encoding='utf8')
for case, x in cases.items():
    compact = {k: v for k, v in x.items() if k not in ('source_sha256', 'UE_CRC_sampled_all_session')}
    compact['sampled_failed_crc'] = [v for v in x['UE_CRC_sampled_all_session']['by_mcs_tbs_rv'] if v['fail']]
    print(case, json.dumps(compact))
print('report', out, hashlib.sha256(out.read_bytes()).hexdigest())
