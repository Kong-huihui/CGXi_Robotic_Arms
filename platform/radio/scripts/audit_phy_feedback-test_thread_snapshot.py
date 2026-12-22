"""Small offline checks for stat offsets and cross-generation delta rejection."""
import copy
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from owned_thread_snapshot import parse_stat
from thread_snapshot_delta import compare

tail=['0']*50;tail[0]='R';tail[1]='77';tail[11]='14';tail[12]='15';tail[19]='22';tail[36]='39'
parsed=parse_stat('123 (name with ) spaces) '+' '.join(tail))
assert parsed=={'state':'R','ppid':77,'utime_ticks':14,'stime_ticks':15,'start_ticks':22,'current_cpu':39}
row={'tid':101,'comm':'pdcp_timer','start_ticks':4,'current_cpu':6,'scheduler':0,'priority':0,'affinity':[6],
     'utime_ticks':20,'stime_ticks':10,'schedstat_runtime_ns':300000000,'schedstat_run_delay_ns':500000000,
     'schedstat_timeslices':10,'sample_mono_ns':1000000000,'sample_end_mono_ns':1000100000}
before={'role':'gnb','case':'fixture','pid':100,'process_start_ticks':3,'supervisor_pid':99,'supervisor_start_ticks':2,
        'boot_id':'fixture','exe':'/fixture/nr-softmodem','exe_sha256':'fixture','clk_tck':100,
        'sample_mono_ns':1000000000,'sample_end_mono_ns':1000100000,'threads':[row]}
after=copy.deepcopy(before);after['sample_mono_ns']+=10000000000;after['sample_end_mono_ns']+=10000000000
r=after['threads'][0];r['sample_mono_ns']+=10000000000;r['sample_end_mono_ns']+=10000000000
r['schedstat_runtime_ns']+=1000000000;r['schedstat_run_delay_ns']+=2000000000;r['schedstat_timeslices']+=100
r['utime_ticks']+=90;r['stime_ticks']+=10
result=compare(before,after);d=result['threads'][0]
assert d['seconds']==10 and d['cpu_pct']==10 and d['runnable_wait_pct']==20 and d['runtime_ms']==1000
for key in ('process_start_ticks','supervisor_start_ticks','exe_sha256','boot_id'):
    wrong=copy.deepcopy(after);wrong[key]=str(wrong[key])+'changed'
    try:compare(before,wrong);raise RuntimeError('Failed to reject identity change: '+key)
    except AssertionError:pass
reused=copy.deepcopy(after);reused['threads'][0]['start_ticks']+=1
assert compare(before,reused)['reused_tids']==[101] and compare(before,reused)['threads']==[]
reset=copy.deepcopy(after);reset['threads'][0]['schedstat_runtime_ns']=1
try:compare(before,reset);raise RuntimeError('Failed to reject counter reset')
except AssertionError:pass
report={'passed':True,'synthetic_only':True,'checks':['proc stat offsets with parentheses/spaces in comm','runtime and runnable-delay units','radio/supervisor generation and binary identity mismatch rejection','TID reuse separated from valid deltas','counter reset rejection']}
Path(__file__).with_name('thread-snapshot-selftest.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
print(json.dumps(report))
