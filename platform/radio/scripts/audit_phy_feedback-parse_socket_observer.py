"""Summarize only the test's busiest sender socket from a private observer JSONL."""
import argparse
import json
import re
import statistics
from pathlib import Path

def rate_mbps(text):
    m = re.fullmatch(r'([\d.]+)([KMG]?)bps', text)
    return float(m[1]) * {'':1, 'K':1e3, 'M':1e6, 'G':1e9}[m[2]] / 1e6 if m else None

def net_values(snapshot):
    result = {}
    for content in snapshot.get('proc_net', {}).values():
        lines = content.splitlines()
        for i in range(0, len(lines) - 1, 2):
            keys, vals = lines[i].split(), lines[i+1].split()
            if not keys or not vals or keys[0] != vals[0]:
                continue
            for key, value in zip(keys[1:], vals[1:]):
                if value.lstrip('-').isdigit():
                    result[keys[0].rstrip(':') + '.' + key] = int(value)
    return result

def udp_values(data):
    grouped = {}
    for item in data:
        udp = item.get('udp', {})
        lines = udp.get('ss', '').splitlines()
        for i,line in enumerate(lines):
            inode = re.search(r'\bino:(\d+)', line)
            pid = re.search(r'\bpid=(\d+)', line)
            if not inode or not pid or i + 1 >= len(lines):
                continue
            memory = dict(re.findall(r'\b([a-z]+)(\d+)', lines[i+1]))
            if 'rb' not in memory or 'd' not in memory:
                continue
            fields = line.split()
            owner = udp.get('owners', {}).get(pid[1], {})
            rec = {'unix':item['unix'], 'event':item['event'], 'drops':int(memory['d']),
                   'rx_queue_bytes':int(fields[1]), 'rx_memory_bytes':int(memory.get('r', '0')),
                   'receive_buffer_bytes':int(memory['rb'])}
            entry = grouped.setdefault(inode[1], {'pid':int(pid[1]), 'exe':owner.get('exe'),
                                                    'netns':owner.get('netns'), 'local':fields[3], 'samples':[]})
            entry['samples'].append(rec)
    for entry in grouped.values():
        rows = entry['samples']
        entry['drops_first'] = rows[0]['drops']
        entry['drops_last'] = rows[-1]['drops']
        entry['drops_delta'] = rows[-1]['drops'] - rows[0]['drops']
        entry['max_rx_queue_bytes'] = max(x['rx_queue_bytes'] for x in rows)
        entry['max_rx_memory_bytes'] = max(x['rx_memory_bytes'] for x in rows)
        entry['receive_buffer_bytes'] = sorted({x['receive_buffer_bytes'] for x in rows})
        entry['receive_buffer_first_bytes'] = rows[0]['receive_buffer_bytes']
        entry['receive_buffer_last_bytes'] = rows[-1]['receive_buffer_bytes']
        entry['buffer_transitions'] = [{'unix':b['unix'], 'old':a['receive_buffer_bytes'], 'new':b['receive_buffer_bytes']}
                                       for a,b in zip(rows, rows[1:]) if a['receive_buffer_bytes'] != b['receive_buffer_bytes']]
        entry['drop_events'] = [{'unix':b['unix'], 'delta':b['drops']-a['drops']}
                               for a,b in zip(rows, rows[1:]) if b['drops'] > a['drops']]
    return grouped

def upf_sched_values(data):
    rows = []
    for item in data:
        worker = item.get('udp', {}).get('upf_worker_sched', {})
        if item.get('event') != 'sample' or 'runtime_ns' not in worker:
            continue
        rows.append({'unix':item['unix'], **worker})
    result = {'samples':rows}
    if len(rows) < 2:
        return result
    result.update(runtime_ms=(rows[-1]['runtime_ns']-rows[0]['runtime_ns'])/1e6,
                  run_delay_ms=(rows[-1]['run_delay_ns']-rows[0]['run_delay_ns'])/1e6,
                  elapsed_s=rows[-1]['unix']-rows[0]['unix'],
                  observed_cpus=sorted({x['cpu'] for x in rows}),
                  observed_affinities=[list(x) for x in sorted({tuple(x['affinity']) for x in rows})])
    intervals=[]
    for a,b in zip(rows, rows[1:]):
        intervals.append({'unix':b['unix'], 'runtime_ms':(b['runtime_ns']-a['runtime_ns'])/1e6,
                          'run_delay_ms':(b['run_delay_ns']-a['run_delay_ns'])/1e6})
    result['intervals']=intervals
    result['max_interval_run_delay_ms']=max(x['run_delay_ms'] for x in intervals)
    result['max_interval_runtime_ms']=max(x['runtime_ms'] for x in intervals)
    return result

def tcp_info_values(data):
    rows, errors = [], []
    for item in data:
        if item.get('event') != 'sample':
            continue
        values = item.get('tcp_info', [])
        errors.extend({'unix': item['unix'], **v} for v in values if 'error' in v)
        candidates = [v for v in values if v.get('bytes_sent', 0) > 100000]
        if candidates:
            rows.append({'unix': item['unix'], **max(candidates, key=lambda v: v['bytes_sent'])})
    result = {'samples': rows, 'errors': errors, 'summary': {'socket_samples': len(rows)}}
    if not rows:
        return result
    summary = result['summary']
    summary['congestion_algorithms'] = sorted({v['congestion'] for v in rows})
    summary['socket_inodes'] = sorted({v['inode'] for v in rows})
    for key in ('snd_wnd', 'cwnd_bytes', 'so_sndbuf', 'so_rcvbuf', 'rwnd_limited_us',
                'sndbuf_limited_us', 'busy_time_us', 'rtt_us', 'min_rtt_us'):
        values = [v[key] for v in rows]
        summary[key] = {'min': min(values), 'median': statistics.median(values), 'max': max(values)}
    summary['snd_wnd_below_cwnd_samples'] = sum(v['snd_wnd'] < v['cwnd_bytes'] for v in rows)
    if len(summary['socket_inodes']) == 1:
        for key in ('rwnd_limited_us', 'sndbuf_limited_us', 'busy_time_us', 'bytes_acked', 'bytes_retrans'):
            summary[key + '_delta_observed'] = rows[-1][key] - rows[0][key]
    return result

def parse(path):
    data = [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]
    samples = []
    for item in data:
        if item.get('event') != 'sample':
            continue
        lines = item.get('ss', '').splitlines()
        candidates = []
        for i, line in enumerate(lines):
            if '10.45.0.1:55231' not in line or i + 1 >= len(lines):
                continue
            info = lines[i+1]
            fields = dict(re.findall(r'\b(\w+):([^\s]+)', info))
            # The control socket has only a fewKB; reverse-TCP data sends manyMB.
            sent = int(fields.get('bytes_sent', '0'))
            if sent < 100000:
                continue
            queues = line.split()
            record = {'unix': item['unix'], 'elapsed_s': item['elapsed_s'], 'bytes_sent': sent,
                      'recv_q_bytes': int(queues[1]), 'send_q_bytes': int(queues[2]),
                      'app_limited': 'app_limited' in info.split()}
            for key in ('cwnd', 'mss', 'bytes_acked', 'bytes_retrans', 'delivered', 'snd_wnd', 'rcv_space', 'unacked', 'notsent', 'lost', 'sacked'):
                if key in fields and fields[key].isdigit():
                    record[key] = int(fields[key])
            # ss omits these standard TCP-info counters when they are zero.
            for key in ('unacked', 'notsent', 'lost', 'sacked'):
                record.setdefault(key, 0)
            for key in ('rtt', 'rto', 'minrtt'):
                if key in fields:
                    try: record[key + '_ms'] = float(fields[key].split('/')[0])
                    except ValueError: pass
            for key in ('busy', 'rwnd_limited', 'sndbuf_limited'):
                # rwnd/sndbuf append a cumulative percentage, e.g. 154ms(1.5%).
                if key in fields and (match := re.fullmatch(r'(\d+)ms(?:\([\d.]+%\))?', fields[key])):
                    record[key + '_ms'] = int(match[1])
            if 'busy_ms' in record:
                # Verified iproute2 5.15 prints these iff nonzero when busy is present.
                for key in ('rwnd_limited', 'sndbuf_limited'):
                    if key not in fields:
                        record[key + '_ms'] = 0
            for key in ('pacing_rate', 'delivery_rate'):
                if m := re.search(r'\b' + key + r'\s+(\S+)', info):
                    record[key + '_mbps'] = rate_mbps(m[1])
            if 'mss' in record and 'cwnd' in record:
                record['cwnd_bytes'] = record['mss'] * record['cwnd']
            candidates.append(record)
        if candidates:
            samples.append(max(candidates, key=lambda x:x['bytes_sent']))
    summary = {'socket_samples':len(samples), 'observer_samples':sum(x.get('event')=='sample' for x in data)}
    if samples:
        summary['app_limited_samples'] = sum(x['app_limited'] for x in samples)
        for key in ('recv_q_bytes', 'send_q_bytes', 'notsent', 'unacked', 'lost', 'sacked', 'cwnd_bytes', 'rtt_ms', 'pacing_rate_mbps', 'delivery_rate_mbps',
                    'rwnd_limited_ms', 'sndbuf_limited_ms', 'busy_ms', 'snd_wnd', 'rcv_space'):
            values = [row[key] for row in samples if row.get(key) is not None]
            if values:
                summary[key] = {'min':min(values), 'median':statistics.median(values), 'max':max(values)}
        for key in ('busy_ms', 'rwnd_limited_ms', 'sndbuf_limited_ms', 'bytes_sent', 'bytes_acked', 'bytes_retrans'):
            values = [row[key] for row in samples if key in row]
            if values:
                summary[key + '_delta_observed'] = values[-1] - values[0]
    before = next((net_values(x) for x in data if x.get('event')=='before'), {})
    after = next((net_values(x) for x in data if x.get('event')=='after'), {})
    net_delta = {key:after[key]-value for key,value in before.items() if key in after and after[key]!=value}
    return {'summary':summary, 'samples':samples, 'global_host_proc_net_delta':net_delta,
            'udp_sockets':udp_values(data),
            'upf_worker_sched':upf_sched_values(data),
            'tcp_info':tcp_info_values(data),
            'limitations':['ss is a 1-second snapshot and can miss short stalls.',
                           'app_limited labels delivery-rate estimator history, not conclusive current userspace starvation.',
                           'rwnd/sndbuf/busy are cumulative socket times; use deltas, not direct duration percentages from min/max.',
                           'proc/net counters cover the whole gNB host, not just this iperf socket.',
                           'Busiest sender selects one TCP stream; this observer is designed for the single-flow case.']}

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('jsonl')
    parser.add_argument('--output')
    args = parser.parse_args()
    result = parse(args.jsonl)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result['summary'], indent=2))
    if result['udp_sockets']:
        print(json.dumps({'udp_sockets':{key:{k:v for k,v in value.items() if k not in ['samples','drop_events']}
                                         for key,value in result['udp_sockets'].items()}}, indent=2))
    if result['upf_worker_sched'].get('elapsed_s'):
        print(json.dumps({'upf_worker_sched':{k:v for k,v in result['upf_worker_sched'].items() if k not in ['samples','intervals']}}, indent=2))
