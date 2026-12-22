"""Compare two verified read-only owned-thread snapshots; local files only."""
import argparse
import json
from pathlib import Path

COUNTERS=('utime_ticks','stime_ticks','schedstat_runtime_ns','schedstat_run_delay_ns','schedstat_timeslices')

def compare(before,after):
    for key in ('role','case','pid','process_start_ticks','supervisor_pid','supervisor_start_ticks','boot_id','exe','exe_sha256','clk_tck'):
        assert before[key]==after[key],('Different process generation or binary',key)
    assert after['sample_mono_ns']>before['sample_end_mono_ns'],'Snapshots overlap or are out of order'
    old={r['tid']:r for r in before['threads']};rows=[];new=[];reused=[]
    for end in after['threads']:
        start=old.get(end['tid'])
        if start is None:new.append(end['tid']);continue
        if start['start_ticks']!=end['start_ticks']:
            reused.append(end['tid']);continue
        assert start['comm']==end['comm'],('Thread renamed within measurement',end['tid'])
        dt=(end['sample_mono_ns']-start['sample_mono_ns'])/1e9
        delta={key:end[key]-start[key]for key in COUNTERS};assert all(v>=0 for v in delta.values())
        rows.append({'tid':end['tid'],'comm':end['comm'],'start_ticks':end['start_ticks'],'seconds':dt,
                     'delta':delta,'runtime_ms':delta['schedstat_runtime_ns']/1e6,
                     'runnable_wait_ms':delta['schedstat_run_delay_ns']/1e6,
                     'cpu_pct':delta['schedstat_runtime_ns']/dt/1e7,
                     'runnable_wait_pct':delta['schedstat_run_delay_ns']/dt/1e7,
                     'utime_ms':delta['utime_ticks']*1000/before['clk_tck'],
                     'stime_ms':delta['stime_ticks']*1000/before['clk_tck'],
                     'policy_before':{k:start[k]for k in ('scheduler','priority','affinity')},
                     'policy_after':{k:end[k]for k in ('scheduler','priority','affinity')},
                     'cpu_before':start['current_cpu'],'cpu_after':end['current_cpu']})
    return {'role':before['role'],'case':before['case'],'pid':before['pid'],
            'interval_seconds':(after['sample_mono_ns']-before['sample_mono_ns'])/1e9,
            'threads':sorted(rows,key=lambda x:x['runnable_wait_ms'],reverse=True),
            'new_threads':new,'reused_tids':reused,
            'ended_threads':sorted(set(old)-{r['tid']for r in after['threads']}),
            'limitations':['Run delay is runnable-queue delay, not mutex/condition wait time.',
                           'A slow synchronous join can have low run_delay because the actor sleeps waiting for its worker.',
                           'Measurement endpoints include sequential snapshot duration; no instant cross-thread simultaneity is claimed.']}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('before');p.add_argument('after');p.add_argument('--output',required=True);a=p.parse_args()
    result=compare(json.loads(Path(a.before).read_text()),json.loads(Path(a.after).read_text()))
    Path(a.output).write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
    print(json.dumps({**{k:v for k,v in result.items()if k!='threads'},'largest_wait_threads':result['threads'][:12]},indent=2))
