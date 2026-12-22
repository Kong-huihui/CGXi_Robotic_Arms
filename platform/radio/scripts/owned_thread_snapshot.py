# REFERENCE_RELIABLE_V2_REGISTERED
"""One read-only snapshot of threads in a verified owned radio session.

No observer loop, scheduling changes, file writes, or RF launch. Prints JSON.
Require an existing matching thread-tuning start-tick record, or provide the
start tick returned by an earlier verified snapshot with --expected-start-ticks.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import time

ROOTS={'gnb':Path('/home/yuzhuo/fix_oran/hardware_migration_20261113'),
       'ue':Path('/home/kong/fix_oran/hardware_migration_20261113')}

def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1048576),b''):h.update(chunk)
    return h.hexdigest()

def parse_stat(text):
    # comm can contain spaces and parentheses; fields after its final ')' are fixed.
    tail=text.rsplit(')',1)[1].split()
    assert len(tail)>36,'Incomplete /proc stat'
    return {'state':tail[0],'ppid':int(tail[1]),'utime_ticks':int(tail[11]),
            'stime_ticks':int(tail[12]),'start_ticks':int(tail[19]),'current_cpu':int(tail[36])}

def stat(path):return parse_stat((path/'stat').read_text())

def argv(path):return [x.decode() for x in (path/'cmdline').read_bytes().split(b'\0') if x]

def executable_identity(root,role,manifest):
    name='nr-softmodem' if role=='gnb' else 'nr-uesoftmodem'
    if role=='gnb' and manifest.get('experiment_options',{}).get('reference_current_io'):
        from reference_gnb_live import verify_live
        command=manifest['command'];work=Path(command[command.index('-O')+1]).parent
        proof=verify_live(root,work,manifest)
        return Path(proof['executable']),proof['executable_sha256'],command[3:]
    if manifest.get('reference_reliable_v2'):
        assert role=='ue','Reference v2 only applies to UE'
        from reference_reliable_v2 import verify_live
        binding=manifest['reference_reliable_v2']
        verify_live(root,root/'private'/binding['case'],manifest)
        return Path(binding['executable']),binding['executable_sha256'],manifest['command'][3:]
    record=manifest.get('ue_pipeline_variant')
    if record:
        assert role=='ue' and record.get('runtime_verified') is True,'Unverified pipeline variant'
        variant_name=record['name'];assert re.fullmatch(r'[A-Za-z0-9_-]+',variant_name)
        operation=root/'variants'/variant_name;package=operation/'pipeline5'
        assert operation.resolve()==operation and package.resolve()==package,'Symlinked variant directory'
        descriptor=package/'variant-manifest.json'
        state=json.loads((operation/'state.json').read_text())
        registered=json.loads(descriptor.read_text())
        assert state.get('phase')=='complete' and state.get('main_build_restored') is True
        assert state.get('baseline_outputs_exact') is True and state.get('variant_ready') is True
        assert registered.get('launch_ready') is True and registered.get('actual_binary_pipeline_slots')==5
        assert registered.get('requires_explicit_variant_aware_launcher') is True
        assert sha(descriptor)==record['variant_manifest_sha256'],'Variant registration changed'
        exe=package/name
        assert registered.get('executable')==str(exe)==record['executable']
        expected=registered['executable_sha256']
        assert expected==record['executable_sha256']
    else:
        exe=root/'ran/build-dpdkrf'/name;expected=manifest['files'][str(exe)]
    assert not exe.is_symlink() and exe.resolve()==exe and exe.is_file(),'Unexpected executable path'
    assert manifest['files'][str(exe)]==expected and sha(exe)==expected,'Executable differs from session manifest'
    command=manifest['command'];assert command[:3]==['taskset','-c',command[2]] and command[3]==str(exe)
    return exe,expected,command[3:]

def snapshot(role,case,expected_start_ticks=None):
    assert os.geteuid()==0,'Use the owned root maintenance path'
    assert re.fullmatch(r'[A-Za-z0-9_-]+',case)
    root=ROOTS[role];work=root/'private'/case
    assert work.resolve()==work,'Symlinked session directory'
    manifest=json.loads((work/'manifest.json').read_text());assert manifest['role']==role
    exe,exe_sha,expected_argv=executable_identity(root,role,manifest)
    pid=int((work/'radio.pid').read_text());supervisor=int((work/'supervisor.pid').read_text())
    assert pid>1 and supervisor>1 and pid!=supervisor
    proc=Path('/proc')/str(pid);parent=Path('/proc')/str(supervisor)
    process_before=stat(proc);parent_before=stat(parent)
    assert (proc/'exe').resolve()==exe and (proc/'cwd').resolve()==work
    assert argv(proc)==expected_argv,'Process command differs from manifest'
    assert process_before['ppid']==supervisor,'Radio is not owned by recorded supervisor'
    parent_args=argv(parent)
    script=str(root/'scripts/radio_session.py')
    assert script in parent_args
    script_index=parent_args.index(script)
    assert parent_args[script_index+1:script_index+3]==[role,case],'Supervisor role/case differs'
    assert (parent/'exe').resolve().name.startswith('python'),'Unexpected supervisor executable'
    assert parent_before['start_ticks']<=process_before['start_ticks'],'Supervisor younger than radio process'
    provenance=[]
    if expected_start_ticks is not None:
        assert process_before['start_ticks']==expected_start_ticks,'Radio PID has been reused'
        provenance.append('explicit expected start ticks')
    for path in sorted(work.glob('thread-tuning-*.json')):
        saved=json.loads(path.read_text())
        assert saved['pid']==pid and saved['process_start']==process_before['start_ticks'], 'Tuning record belongs to another process generation'
        assert saved['session']==case and saved['role']==role
        provenance.append(path.name)
    assert provenance,'No persisted start-tick identity; use a matching tuning record or --expected-start-ticks'
    start_mono=time.monotonic_ns();start_wall=time.time_ns();threads=[];vanished=[]
    for task in sorted((proc/'task').iterdir(),key=lambda x:int(x.name)):
        try:
            begin=time.monotonic_ns();before=stat(task);tid=int(task.name)
            sched_fields=list(map(int,(task/'schedstat').read_text().split()))
            assert len(sched_fields)==3
            row={'tid':tid,'comm':(task/'comm').read_text().strip(),**before,
                 'scheduler':os.sched_getscheduler(tid),'priority':os.sched_getparam(tid).sched_priority,
                 'affinity':sorted(os.sched_getaffinity(tid)),
                 'schedstat_runtime_ns':sched_fields[0],'schedstat_run_delay_ns':sched_fields[1],
                 'schedstat_timeslices':sched_fields[2],
                 'sample_mono_ns':begin,'sample_end_mono_ns':time.monotonic_ns()}
            assert stat(task)['start_ticks']==before['start_ticks'],'Thread TID generation changed while reading'
            threads.append(row)
        except (FileNotFoundError,ProcessLookupError):vanished.append(int(task.name))
    after=stat(proc);parent_after=stat(parent)
    assert after['start_ticks']==process_before['start_ticks'] and after['ppid']==supervisor
    assert parent_after['start_ticks']==parent_before['start_ticks']
    assert (proc/'exe').resolve()==exe and (proc/'cwd').resolve()==work
    assert int((work/'radio.pid').read_text())==pid and int((work/'supervisor.pid').read_text())==supervisor
    return {'role':role,'case':case,'pid':pid,'process_start_ticks':process_before['start_ticks'],
            'supervisor_pid':supervisor,'supervisor_start_ticks':parent_before['start_ticks'],
            'exe':str(exe),'exe_sha256':exe_sha,'argv_sha256':hashlib.sha256('\0'.join(expected_argv).encode()).hexdigest(),
            'start_identity_provenance':provenance,'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
            'clk_tck':os.sysconf('SC_CLK_TCK'),'sample_wall_ns':start_wall,'sample_mono_ns':start_mono,
            'sample_end_mono_ns':time.monotonic_ns(),'threads':threads,'vanished_threads':vanished,
            'limitations':['Per-thread reads are sequential, not an atomic process snapshot.',
                           'schedstat run_delay counts time runnable but not scheduled; it excludes sleeping/lock-wait duration.',
                           'No idle-period CPU utilization is treated as RF-load evidence.']}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('role',choices=ROOTS);p.add_argument('case')
    p.add_argument('--expected-start-ticks',type=int);a=p.parse_args()
    print(json.dumps(snapshot(a.role,a.case,a.expected_start_ticks)),flush=True)
