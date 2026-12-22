"""Live D455 pair + explicitly archived stationary state. No SDK import or controller."""
import argparse,json,os,shutil,subprocess,tempfile,time,uuid,sys,signal
from pathlib import Path
import math,statistics
import fcntl
src=Path(__file__).resolve().parent
root=src.parents[2]
check=root/'.isaacsim-local/check'
clock=time.monotonic

def stats(v):
    if not v:return None
    a=sorted(v)
    return dict(mean=statistics.mean(a),p50=statistics.median(a),p95=a[math.ceil(.95*len(a))-1],
                p99=a[math.ceil(.99*len(a))-1],maximum=max(a))

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--steps',type=int,default=100)
    p.add_argument('--crf',type=int,choices=(16,20,23,26,29),default=20)
    p.add_argument('--snapshot',default='act40.31k4riha')
    args=p.parse_args()
    if not 1<=args.steps<=1000:raise ValueError('invalid length')
    prior=(check/args.snapshot).resolve(strict=True)
    if prior.parent!=check or not prior.name.startswith('act40.'):raise ValueError('invalid job')
    os.umask(0o077)
    lock=(check/'c6-session.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    job=Path(tempfile.mkdtemp(prefix='shadow5g.',dir=check))
    ipc=job/'ipc'
    ipc.mkdir()
    print('SHADOW_JOB',job,flush=True)
    for name in ['eyes.py','eyes.sh','grip_review.py','temporal.py','wire.py','client.py','sigrec.py']:
        shutil.copy2(src/name,job)
    shutil.copy2(src/'network_policy.py',job/'rgb_act.py')
    for name in ['snapshot.json','measurement.json']:shutil.copy2(prior/name,job)
    state=json.loads((job/'snapshot.json').read_text())[0]['q_deg']+[json.loads((job/'measurement.json').read_text())['gap_mm']]
    subprocess.run(['gcc','-pipe','-fPIC','-shared','-O2','-o',job/'signal_info.so',src/'signal_info.c'],
                   env=dict(os.environ,TMPDIR=str(job)),check=True)
    children=[]
    def start(name,cmd):
        with (job/(name+'.log')).open('x') as f:
            children.append(subprocess.Popen(cmd,cwd=root,stdout=f,stderr=subprocess.STDOUT,
                env=dict(os.environ,CGXI_TLS_DIR=str(src),CGXI_SHADOW_CRF=str(args.crf),
                         OPENBLAS_NUM_THREADS='1',PYTHONNOUSERSITE='1')))
    def wait_for(name,limit):
        end=clock()+limit
        path=ipc/name
        while not path.exists():
            if any(c.poll() is not None for c in children) or (ipc/'failed').exists():
                raise RuntimeError('camera or policy exited, see job logs')
            if clock()>end:raise TimeoutError(name)
            time.sleep(.0005)
        return path
    summary=dict(status='failed',hardware_writes=0,mode='live_cameras_archived_state',state_source=prior.name,
                 controller_connected=False,planned=args.steps)
    timings,ages,model,sizes,intervals=[],[],[],[],[]
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    try:
        start('eyes',['bash',job/'eyes.sh',job])
        wait_for('beam.rgb',15)
        wait_for('right_wrist.rgb',10)
        start('policy',[root/'act_experiment/.env/bin/python','-Bu',job/'rgb_act.py','--preload'])
        (ipc/'snapshot.ready').touch()
        summary['connection']=json.loads(wait_for('ready',20).read_text())
        seq=[-1,-1]
        run=uuid.uuid4().hex
        last=None
        with (job/'observations.jsonl').open('x',buffering=1) as log:
            for ix in range(args.steps):
                if last is not None:time.sleep(max(0,last+.05-clock()))
                begin=clock()
                request=dict(state=state,token=f'{run}-{ix}',after_frames=seq)
                tmp=ipc/'request.tmp'
                tmp.write_text(json.dumps(request))
                tmp.replace(ipc/'request')
                resp=wait_for('response',3)
                r=json.loads(resp.read_text())
                resp.unlink()
                end=clock()
                if r['token']!=request['token'] or r['epoch']!=109 or not all(
                    j>i for i,j in zip(seq,r['frames'],strict=True)):raise ValueError('bad response')
                if ix==0 and r['action']!=r['actions'][0]:raise ValueError('stale ensemble')
                seq=r['frames']
                elapsed=(end-begin)*1000
                age=(end-min(r['t']))*1000
                print(json.dumps(dict(index=ix,request_ms=elapsed,older_rgb_ms=age,reply=r),allow_nan=False),file=log)
                timings.append(elapsed)
                ages.append(age)
                model.append(r['latency_ms'])
                sizes.append(r['image_bytes'])
                if last is not None:intervals.append((begin-last)*1000)
                last=begin
        summary['status']='complete'
    except BaseException as e:
        summary['error']=str(e)
        raise
    finally:
        (ipc/'quit').touch()
        for child in children:
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(timeout=5)
        summary.update(responses=len(timings),request_ms=stats(timings),older_rgb_ms=stats(ages),
                       latency_ms=stats(model),image_bytes=stats(sizes),interval_ms=stats(intervals),
                       period_misses=sum(v>50 for v in timings),deadline_misses_100ms=sum(v>=100 for v in timings),
                       stale_rgb=sum(v>=150 for v in ages),child_exit=[c.returncode for c in children])
        if any(summary['child_exit']):summary['status']='failed'
        report=json.dumps(summary,indent=2)
        (job/'summary.json').write_text(report+'\n')
        print(report,flush=True)
if __name__=='__main__':main()
