"""Feed returned C6 predictions into the existing isolated mock cabinet, never the SDK."""
import argparse, json, tempfile, shutil, os, subprocess
from pathlib import Path

def main():
    p=argparse.ArgumentParser()
    p.add_argument('run',help='Directory name under act_5g/runs')
    p.add_argument('--whole',action='store_true',help='Validate the entire recorded action stream')
    args=p.parse_args()
    os.umask(0o077)
    src=Path(__file__).resolve().parent
    root=src.parents[2]
    check=root/'.isaacsim-local/check'
    test=(src/'runs'/args.run).resolve(strict=True)
    if test.parent!=src/'runs':raise ValueError('unexpected run')
    summary=json.loads((test/'summary.json').read_text())
    if summary['status']!='complete' or summary['mode']!='recorded_replay':raise ValueError('incomplete run')
    cap=min(summary['predicted_end'] or 1000,1000)
    rows=[json.loads(s) for s in (test/'predictions.jsonl').read_text().splitlines()][:cap]
    if not all(x['index']==ix and x['epoch']==109 for ix,x in enumerate(rows)):raise ValueError('ordering')
    job=Path(tempfile.mkdtemp(dir=check,prefix='mock5g.'))
    print('MOCK_JOB',job,flush=True)
    (job/'ipc').mkdir()
    for f in ['arm.sh','arm.py','act_feedback.py','streaming.py','temporal.py','sigrec.py']:
        shutil.copy2(src/f,job)
    shutil.copy2(check/'act40.31k4riha/snapshot.json',job)
    subprocess.run(['gcc','-pipe','-fPIC','-shared','-O2','-o',job/'signal_info.so',src/'signal_info.c'],
                   env=dict(os.environ,TMPDIR=str(job)),check=True)
    (job/'request.json').write_text(json.dumps(dict(mode='mock',profile='act_temporal_109',step_limit=1000,source=args.run)))
    actions=[r['action'] for r in rows] if args.whole else rows[0]['actions']
    (job/'preview.json').write_text(json.dumps(dict(actions=actions),allow_nan=False))
    with (job/'mock.log').open('x') as log:
        r=subprocess.run(['/bin/bash',job/'arm.sh','mock'],cwd=root,stdout=log,stderr=subprocess.STDOUT)
    tail=(job/'mock.log').read_text()[-1200:]
    print(tail)
    ok=r.returncode==0 and f'FINISHED mock {len(actions)} ' in tail
    report=dict(mode='mock',source=args.run,hardware_writes=0,steps=len(actions),whole=args.whole,
                exit_code=r.returncode,passed=ok)
    (job/'summary.json').write_text(json.dumps(report))
    if not ok:raise SystemExit(1)
if __name__=='__main__':main()
