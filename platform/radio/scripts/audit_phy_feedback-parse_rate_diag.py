"""Offline parser for reporting-only OAI_MAC_RATE_DIAG cumulative counters."""
import argparse
import json
import re
import statistics
from pathlib import Path

UINT32_FIELDS = {'new_rb', 'retx_rb', 'rlc_pdus'}
COUNTERS = ('new_pdsch', 'retx_pdsch', 'new_rb', 'retx_rb', 'tbs_bytes', 'rlc_pdu_bytes', 'rlc_pdus')

def parse(path):
    previous = {}
    rows = []
    intervals = []
    absolute = None
    last_sfn = None
    for number, line in enumerate(Path(path).read_text(encoding='utf-8', errors='replace').splitlines(), 1):
        if m := re.search(r'Frame.Slot (\d+)\.(\d+)', line):
            sfn = int(m[1])
            absolute = sfn if last_sfn is None else absolute + (sfn - last_sfn) % 1024
            last_sfn = sfn
        if 'OAI_MAC_RATE_DIAG rnti=' not in line:
            continue
        fields = dict(re.findall(r'(\w+)=([0-9a-f]+)', line.split('OAI_MAC_RATE_DIAG ', 1)[1]))
        if absolute is None or not set(COUNTERS).issubset(fields):
            continue
        row = {key: (value if key == 'rnti' else int(value)) for key, value in fields.items()}
        row.update(line=number, absolute_frame=absolute)
        rows.append(row)
        old = previous.get(row['rnti'])
        previous[row['rnti']] = row
        if old is None or absolute <= old['absolute_frame'] or row['new_pdsch'] < old['new_pdsch']:
            continue
        dt = (absolute - old['absolute_frame']) / 100
        delta = {key: (row[key] - old[key]) % (2**32) if key in UINT32_FIELDS else row[key] - old[key]
                 for key in COUNTERS}
        if any(v < 0 for v in delta.values()):
            continue
        attempts = delta['new_pdsch'] + delta['retx_pdsch']
        rb = delta['new_rb'] + delta['retx_rb']
        intervals.append({
            'rnti': row['rnti'], 'from_absolute_frame': old['absolute_frame'], 'to_absolute_frame': absolute,
            'seconds': dt, 'delta': delta,
            'new_pdsch_per_s': delta['new_pdsch']/dt,
            'all_pdsch_per_s': attempts/dt,
            'avg_new_prb': delta['new_rb']/delta['new_pdsch'] if delta['new_pdsch'] else None,
            'avg_retx_prb': delta['retx_rb']/delta['retx_pdsch'] if delta['retx_pdsch'] else None,
            'avg_new_tbs_bytes': delta['tbs_bytes']/delta['new_pdsch'] if delta['new_pdsch'] else None,
            'scheduled_first_attempt_tbs_mbps': delta['tbs_bytes']*8/dt/1e6,
            'rlc_pdu_mbps': delta['rlc_pdu_bytes']*8/dt/1e6,
            'rlc_to_tbs_fraction': delta['rlc_pdu_bytes']/delta['tbs_bytes'] if delta['tbs_bytes'] else None,
            'harq_retx_rb_fraction': delta['retx_rb']/rb if rb else None,
            'pending_cached_bytes': row['pending_cached_bytes'],
            'bwp_rb': row['bwp_rb']
        })
    summary = {}
    for rnti in previous:
        selected = [row for row in intervals if row['rnti'] == rnti]
        if not selected:
            continue
        summary[rnti] = {'intervals': len(selected), 'seconds': sum(x['seconds'] for x in selected)}
        for key in ('new_pdsch_per_s', 'all_pdsch_per_s', 'avg_new_prb', 'avg_new_tbs_bytes',
                    'scheduled_first_attempt_tbs_mbps', 'rlc_pdu_mbps', 'rlc_to_tbs_fraction',
                    'harq_retx_rb_fraction', 'pending_cached_bytes'):
            values = [x[key] for x in selected if x[key] is not None]
            summary[rnti][key] = {'min': min(values), 'median': statistics.median(values), 'max': max(values)} if values else None
    return {'source': str(Path(path).resolve()), 'summary': summary, 'rows': rows, 'intervals': intervals,
            'limitations': ['Rates are radio-frame time, not host-clock time.',
                            'TB/RLC byte rates are scheduled bytes, not delivered IP goodput.',
                            'RLC PDU byte rate includes RLC retransmission and control bytes.',
                            'PRB sums are not OFDM-symbol weighted; mixed slots have fewer DL symbols.',
                            'pending_cached_bytes is last RLC status, not a fresh queue snapshot.',
                            'More than one SFN wrap between logs cannot be recovered from frame numbers alone.']}

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log')
    parser.add_argument('--output')
    args = parser.parse_args()
    result = parse(args.log)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result['summary'], indent=2))
