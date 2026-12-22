"""Local bounded comparison of mbuf reuse timing; no host or RF operations."""
from pathlib import Path
import bisect, collections, hashlib, json, re, statistics

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent

def analyze(case):
    r = json.loads((ROOT / f'evidence/{case}-tcp/result.json').read_text())
    path = ROOT / f'private_snapshots/recent/{case}/gnb/radio.log'
    lines = path.read_text(errors='replace').splitlines()
    epoch = int(re.search(r'first slot 0:.*timestamp (\d+)', '\n'.join(lines)).group(1))
    clocks = []
    sn = []
    bounds = []
    backlogs = []
    for n, line in enumerate(lines):
        if 'HARQ_LINK site=GNB_MAC ' in line:
            kv = {k: int(v) for k, v in re.findall(r'(\w+)=(-?\d+)', line)}
            clocks.append((n, kv['wall_ns']/1e9, kv['f'], kv['s']))
        m = re.search(r'rx SN error \d+: sock=0, last=(\d+), cur=(\d+);', line)
        if m:
            prev, curr = map(int, m.groups())
            if 0 < curr-prev < 480000:
                sn.append({'line':n+1, 'hardware_s':(curr*256-epoch)/122880000,
                           'missing':curr-prev-1})
        m = re.search(r'txaddr_offset (-?\d+), slot0_timestamp \((\d+)\), timestamp \((\d+)\)',line)
        if m:
            off, ep, stamp = map(int,m.groups())
            bounds.append({'line':n+1,'offset':off,'hardware_s':(stamp-epoch)/122880000})
        m = re.search(r'slot_id (\d+), diff (\d+), kk_max (\d+)',line)
        if m:
            slot,diff,kk = map(int,m.groups())
            backlogs.append({'line':n+1,'hardware_s':slot*.0005-epoch/122880000,'lag_samples':diff,'lag_slots':kk})
    linenos=[x[0] for x in clocks]
    def neighbor_wall(event):
        j=bisect.bisect(linenos,event['line']-1)
        near=clocks[max(0,j-1):min(len(clocks),j+1)]
        event['adjacent_async_trace_wall_seconds_after_tcp_started']=[round(v[1]-r['started_unix'],6) for v in near]
    groups=[]
    for x in sn:
        if not groups or x['hardware_s']-groups[-1][-1]['hardware_s'] > .15:
            groups.append([])
        groups[-1].append(x)
    summaries=[]
    for g in groups:
        neighbor_wall(g[0]);neighbor_wall(g[-1])
        summaries.append({'hardware_start':g[0]['hardware_s'],'hardware_end':g[-1]['hardware_s'],
                          'visible_events':len(g),'visible_missing':sum(x['missing'] for x in g),
                          'median_gap':statistics.median(x['missing'] for x in g),'max_gap':max(x['missing'] for x in g),
                          'first':g[0],'last':g[-1]})
    for x in backlogs:neighbor_wall(x)
    # Literal log ordering brackets only; collectors are asynchronous and this
    # cannot turn an event into a precise RF/host wall timestamp.
    off=lambda t:r[t]['gnb']['ports']['0']['stats']['/ethdev/stats']
    before,after=off('transport_before'),off('transport_after')
    ts=json.loads((ROOT/f'audit_timing/{case}-thread-deltas.json').read_text())
    poll=next(t for t in ts['roles']['gnb']['rows'] if t['comm']=='lcore-worker-4')
    return {'case':case,'gnb_log_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'receiver_mbps':r['receiver_mbps'],'poll':poll,
            'transport':{k:after[k]-before[k] for k in ['ipackets','opackets','imissed','rx_nombuf','ierrors','oerrors']},
            'cluster_count':len(summaries),'clusters':summaries,'backlog_records':backlogs,
            'bound_count':len(bounds),'bound_offset_counts':dict(collections.Counter(v['offset'] for v in bounds)),
            'tx_short_logs':sum('dpdklib: tx error ' in s for s in lines),
            'allocation_failure_logs':sum('rte_pktmbuf_alloc 364' in s for s in lines),
            'first_data':[s for s in lines if 'REUSE_RX_MBUF_FIRST_DATA' in s],
            'limits':['SN error detail is rate limited; visible missing sum is not total loss.',
                      'Adjacent HARQ wall stamps are asynchronous-log ordering hints, not exact event timestamps.',
                      'Thread snapshots measure cumulative scheduling, not largest stall.']}

if __name__=='__main__':
    report={c:analyze(c) for c in ['reuse153','reuse154']}
    (OUT/'reuse153-154-timing.json').write_text(json.dumps(report,indent=2)+'\n')
    for c,v in report.items():
        print(c,'transport',v['transport'],'pollwait',v['poll']['run_delay_seconds'],
              'clusters',v['cluster_count'],'bounds',v['bound_count'])
        for cl in v['clusters']: print(json.dumps(cl))
