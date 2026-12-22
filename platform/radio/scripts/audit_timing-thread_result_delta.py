"""Local-only before/after owned-radio task accounting, identity checked."""
import json
import sys
from pathlib import Path

root=Path(__file__).resolve().parents[1]
case=sys.argv[1] if len(sys.argv)>1 else 'worker138'
d=json.loads((root/'evidence'/f'{case}-tcp'/'result.json').read_text())
out={'case':case,'throughput_Mbps':d['receiver']['bits_per_second']/1e6,
     'caution':'Two cumulative snapshots bound totals, not maximum scheduling latency or lock waits; run_delay is runnable wait only.',
     'roles':{}}
for role in ['ue','gnb']:
    a=d['transport_before']['radio_threads'][role]
    b=d['transport_after']['radio_threads'][role]
    assert all(a[k]==b[k] for k in ['pid','process_start_ticks','boot_id','exe_sha256'])
    aa={t['tid']:t for t in a['threads']}
    rows=[]
    for t in b['threads']:
        x=aa.get(t['tid'])
        if not x or x['start_ticks']!=t['start_ticks'] or x['comm']!=t['comm']:
            continue
        sec=(t['sample_mono_ns']-x['sample_mono_ns'])/1e9
        run=(t['schedstat_runtime_ns']-x['schedstat_runtime_ns'])/1e9
        wait=(t['schedstat_run_delay_ns']-x['schedstat_run_delay_ns'])/1e9
        assert sec>0 and run>=0 and wait>=0
        rows.append({'tid':t['tid'],'comm':t['comm'],'seconds':sec,
                     'cpu_seconds':run,'run_delay_seconds':wait,
                     'cpu_pct':100*run/sec,'runnable_wait_pct':100*wait/sec,
                     'runnable_wait_fraction_when_runnable':wait/(wait+run) if wait+run else None,
                     'policy':t['scheduler'],'priority':t['priority'],
                     'before_affinity':x['affinity'],'after_affinity':t['affinity'],
                     'before_cpu':x['current_cpu'],'after_cpu':t['current_cpu'],
                     'timeslices':t['schedstat_timeslices']-x['schedstat_timeslices']})
    out['roles'][role]={'pid':a['pid'],'rows':rows}
p=root/'audit_timing'/f'{case}-thread-deltas.json'
p.write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({'output':str(p),'ue_selected':[
    {k:r[k] for k in ['comm','cpu_seconds','run_delay_seconds','cpu_pct','runnable_wait_pct','after_affinity','policy','priority']}
    for r in out['roles']['ue']['rows'] if any(q in r['comm'] for q in ['Tpool','UL','DL','PDCP','RLC','pdcp','time','UEthread'])]},indent=2))
