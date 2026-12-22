"""Bounded read-only process/memory monitor, started before a long RF test."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import time

SCHEMA_VERSION = 2
PERIOD_SECONDS = 5


def record_sample(report, row):
    """Aggregate monotonic sampling gaps without treating samples as packet evidence."""
    previous = report.get('last')
    if previous is not None:
        gap = row['elapsed'] - previous['elapsed']
        assert gap > 0, 'Monotonic sample time did not advance'
        report['max_sample_gap_seconds'] = max(report['max_sample_gap_seconds'], gap)
        wall_step = abs((row['unix'] - previous['unix']) - gap)
        report['max_wall_clock_step_seconds'] = max(report['max_wall_clock_step_seconds'], wall_step)
    report['samples'] += 1
    report.setdefault('first', row)
    report['last'] = row
    report['max_rss_kib'] = max(report.get('max_rss_kib', 0), row.get('VmRSS', 0))


def file_identity(path):
    value = path.stat()
    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('role',choices=['gnb','ue'])
    p.add_argument('case')
    p.add_argument('--seconds',type=int,required=True)
    a=p.parse_args()
    assert re.fullmatch('[A-Za-z0-9_-]+',a.case) and 10<=a.seconds<=3700
    root=Path('/home/'+('yuzhuo' if a.role=='gnb' else 'kong')+'/fix_oran/hardware_migration_20261113')
    work=root/'private'/a.case
    assert work.resolve()==work and not work.is_symlink()
    os.nice(19);os.sched_setaffinity(0,{0})
    manifest=json.loads((work/'manifest.json').read_text())
    assert manifest['role']==a.role
    pid=int((work/'radio.pid').read_text());proc=Path('/proc')/str(pid)
    start_ticks=lambda:int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
    original=start_ticks();exe=Path(manifest['command'][3]);log=(work/'radio.log').stat()
    assert exe.is_absolute() and exe.resolve()==exe and not exe.is_symlink()
    assert (proc/'exe').resolve()==exe and (proc/'cwd').resolve()==work
    boot_path=Path('/proc/sys/kernel/random/boot_id');boot_id=boot_path.read_text().strip()
    assert re.fullmatch('[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}',boot_id)
    exe_identity=file_identity(exe)
    digest=hashlib.sha256(exe.read_bytes()).hexdigest()
    assert digest==manifest['files'][str(exe)]
    assert file_identity(exe)==exe_identity and file_identity(proc/'exe')==exe_identity
    report={'schema_version':SCHEMA_VERSION,'case':a.case,'role':a.role,'pid':pid,
            'start_ticks':original,'exe_sha256':digest,'exe':str(exe),'cwd':str(work),'boot_id':boot_id,
            'helper_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'started_unix':time.time(),'period_seconds':PERIOD_SECONDS,'requested_seconds':a.seconds,
            'samples':0,'identity_errors':[],'max_sample_gap_seconds':0,'max_wall_clock_step_seconds':0,
            'scope':'Five-second process identity and memory samples; not proof of uninterrupted packet service'}
    started=time.monotonic()
    try:
        with (work/'continuity-memory.jsonl').open('x') as out:
            while time.monotonic()-started<a.seconds:
                if not proc.exists():
                    report['ended_reason']='radio_exited';break
                try:
                    assert start_ticks()==original,'PID was reused'
                    assert (proc/'exe').resolve()==exe and (proc/'cwd').resolve()==work,'Executable or cwd changed'
                    assert int((work/'radio.pid').read_text())==pid,'Session radio PID changed'
                    assert boot_path.read_text().strip()==boot_id,'Host boot identity changed'
                    assert file_identity(exe)==exe_identity and file_identity(proc/'exe')==exe_identity,'Executable file identity changed'
                    for fd in ('1','2'):
                        actual=(proc/'fd'/fd).stat()
                        assert (actual.st_dev,actual.st_ino)==(log.st_dev,log.st_ino),'Radio log changed'
                    memory={k:int(v) for k,v in re.findall(r'^(VmRSS|VmHWM|Threads):\s*(\d+)',(proc/'status').read_text(),re.M)}
                    row={'unix':time.time(),'elapsed':time.monotonic()-started,**memory}
                    out.write(json.dumps(row)+'\n');out.flush()
                    record_sample(report,row)
                    if report['samples']==1:
                        (work/'continuity-memory-ready.json').write_text(json.dumps(report)+'\n')
                except (FileNotFoundError,ProcessLookupError):
                    report['ended_reason']='radio_exited_during_sample';break
                except AssertionError as error:
                    report['identity_errors'].append(str(error));report['ended_reason']='identity_error';break
                time.sleep(PERIOD_SECONDS)
            else:report['ended_reason']='bounded_duration_reached'
    finally:
        report['ended_unix']=time.time();report['elapsed_seconds']=time.monotonic()-started
        (work/'continuity-memory-summary.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(report),flush=True)


if __name__=='__main__':main()
