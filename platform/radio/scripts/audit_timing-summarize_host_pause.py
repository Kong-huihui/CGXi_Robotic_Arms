"""Summarize one local capture; never connects to a host."""
import argparse
import collections
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('capture', type=Path)
    args = parser.parse_args()
    meta, ready, rows, events = None, None, [], []
    for line in args.capture.open(encoding='utf-8'):
        item = json.loads(line)
        if item['type'] == 'ready_wait':
            ready = item
        elif item['type'] == 'capture_metadata':
            meta = item
        elif item['type'] == 'samples':
            rows.extend(item['rows'])
        else:
            events.append(item)
    if not meta:
        raise SystemExit('Capture is incomplete: no capture_metadata yet')
    by_tid = collections.defaultdict(list)
    for row in rows:
        by_tid[row['tid']].append(row)
    result = {'capture': str(args.capture.resolve()), 'ready': ready, 'metadata': meta,
              'thread_summaries': {}, 'interesting_poll_samples': [],
              'log_windows': [e for e in events if e['type'] == 'log_window'],
              'irq_deltas': [e for e in events if e['type'] == 'irq_delta_cpu4'],
              'interpretation_limits': [
                  '10ms samples can miss submillisecond pauses and must not be used to exclude them.',
                  'Sampling delay/overruns reflect observer scheduling; large sample gaps are not target pauses.',
                  'R state plus low CPU runtime suggests runnable descheduling, not proof of its exact cause.',
                  'A syscall/wchan snapshot may race the earlier stat sample.',
                  'sched_schedstats=0 invalidates runqueue_ns as evidence of no scheduler delay.',
                  'DPDK polls RX; Linux interrupt counts are not per-packet RX-completion evidence.',
                  'Active poll CPU with sequence gaps cannot alone distinguish upstream packet loss from NIC/driver drops.'
              ]}
    for tid, values in by_tid.items():
        task = meta['tasks'].get(str(tid), {})
        labels = collections.Counter()
        suspicious = []
        streak_start = None
        longest_streak_ns = 0
        for row in values:
            delta = row.get('sample_delta_ns', 0)
            runtime = row.get('runtime_delta_ns', 0)
            blocked = row.get('blocked_on')
            if blocked:
                labels['observed_' + blocked] += 1
                if row['s'] != 'R':
                    labels['sleeping_' + blocked] += 1
            low = delta > 0 and runtime < delta * 0.25
            if row['s'] == 'R' and low:
                labels['runnable_low_runtime'] += 1
                if streak_start is None:
                    streak_start = row['t_ns'] - delta
                longest_streak_ns = max(longest_streak_ns, row['t_ns'] - streak_start)
            else:
                streak_start = None
            if task.get('name') == 'lcore-worker-4' and (row['s'] != 'R' or low or blocked):
                suspicious.append(row)
        first, last = values[0], values[-1]
        elapsed = (last['t_ns'] - first['t_ns']) / 1e9
        runtime = ((last['runtime_ns'] or 0) - (first['runtime_ns'] or 0)) / 1e9
        result['thread_summaries'][str(tid)] = {
            **task, 'samples': len(values), 'elapsed_seconds': elapsed,
            'cpu_seconds': runtime, 'cpu_percent_of_one_logical_cpu': 100 * runtime / elapsed if elapsed else None,
            'states': dict(collections.Counter(x['s'] for x in values)),
            'observed_blocking_or_low_runtime': dict(labels),
            'longest_runnable_low_runtime_streak_ms': longest_streak_ns / 1e6,
            'max_sample_gap_ms': max((x.get('sample_delta_ns', 0) for x in values), default=0) / 1e6}
        if task.get('name') == 'lcore-worker-4':
            result['interesting_poll_samples'].extend(suspicious)
    output = args.capture.with_suffix('.summary.json')
    output.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps({'summary': str(output.resolve()),
                      'observer_cpu_seconds': meta['observer_cpu_seconds'],
                      'duration_seconds': meta['duration_seconds'],
                      'missed_sampling_ticks': meta['missed_sampling_ticks'],
                      'poll': [v for v in result['thread_summaries'].values()
                               if v.get('name') == 'lcore-worker-4']}))


if __name__ == '__main__':
    main()
