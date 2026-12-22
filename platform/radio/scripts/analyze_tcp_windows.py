"""Summarize receiver intervals without dropping TCP startup or low-rate seconds."""
import argparse
import hashlib
import json
import statistics
from pathlib import Path


def summarize(case):
    folder = Path('evidence') / (case + '-tcp')
    result = json.loads((folder / 'result.json').read_text(encoding='utf-8'))
    assert result['protocol'] == 'TCP' and result['direction'] in ('dl','ul')
    path = folder / ('client.json' if result['direction']=='dl' else 'server.json')
    raw = path.read_bytes()
    data = json.loads(raw)
    rows = [item['sum'] for item in data['intervals']]
    assert rows and all(not r.get('sender') and not r.get('omitted') for r in rows)
    assert all(r['end'] > r['start'] and r['bytes'] >= 0 for r in rows)
    assert all(abs(a['end'] - b['start']) < .005 for a, b in zip(rows, rows[1:]))
    assert data['end']['sum_received'] == result['receiver']
    byte_difference = result['receiver']['bytes'] - sum(r['bytes'] for r in rows)

    def window(selected):
        start, end = selected[0]['start'], selected[-1]['end']
        size = sum(r['bytes'] for r in selected)
        return {'start': start, 'end': end, 'seconds': end-start,
                'bytes': size, 'receiver_mbps': 8*size/(end-start)/1e6}

    rates = [8*r['bytes']/(r['end']-r['start'])/1e6 for r in rows]
    # Group actual complete intervals; no interpolation or omitted warm-up.
    groups = [window(rows[n:n+60]) for n in range(0, len(rows), 60)]
    rolling = [window(rows[n:n+60]) for n in range(len(rows)-59)]
    answer = {'case': case, 'direction':result['direction'], 'receiver_source':path.name,
              'source_sha256': hashlib.sha256(raw).hexdigest(),
              'receiver_mbps': result['receiver_mbps'],
              'seconds': result['receiver']['seconds'],
              'tcp_retransmits': result['sender'].get('retransmits'),
              'interval_count': len(rows), 'zero_byte_intervals':sum(r['bytes']==0 for r in rows),
              'all_received_bytes_accounted': byte_difference == 0,
              'final_minus_interval_bytes': byte_difference,
              'per_interval_mbps': {'min': min(rates), 'median': statistics.median(rates), 'max': max(rates)},
              'successive_60_interval_windows': groups,
              'minimum_rolling_60_interval_window': min(rolling, key=lambda r: r['receiver_mbps']) if rolling else None,
              'interpretation': 'All TCP startup and low-rate intervals retained. Groups use actual timestamps; a final short group is not a full 60-second acceptance window. Any difference between iperf interval and final byte counters is reported without redistribution; the final receiver counter remains authoritative for the full test.'}
    (folder / 'receiver-windows.json').write_text(json.dumps(answer, indent=2)+'\n', encoding='utf-8')
    return answer


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', nargs='+')
    for name in parser.parse_args().case:
        assert name and all(c.isalnum() or c in '-_' for c in name)
        print(json.dumps(summarize(name)))
