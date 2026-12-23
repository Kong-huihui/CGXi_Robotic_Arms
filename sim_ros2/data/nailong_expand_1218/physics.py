from pathlib import Path
import sys,json,shutil,subprocess,time,hashlib
here=Path(__file__).resolve().parent
dest=here/'baked'
plans=(here/'out/simulation/pick_200').resolve()
def run(label,*groups):
 args=[]
 for n,g in enumerate(groups):
    assert 0<len(g)<=25
    args.extend([label+str(n),' '.join(map(str,g)),str(plans)])
 print('START',time.ctime(),args,flush=True)
 rc=subprocess.run(['bash',str(here/'pair.sh'),*args]).returncode
 for n,g in enumerate(groups):
    log=(here/f'test_{label}{n}.log').read_text()
    folder=Path(log.split('ROS_SIM_OUTPUT ')[1].splitlines()[0])
    for i in g:
        if i<=100:continue
        ck=folder/f'{i}.json'
        if not ck.exists():
            print('Missing',i,log[-500:]);continue
        meta=json.loads(ck.read_text())
        assert meta['plan_sha256']==hashlib.sha256((plans/ck.name).read_bytes()).hexdigest()
        if not meta['passed']:
            print('FAIL',i,[k for k,v in meta['checks'].items() if not v],meta['unexpected'],round(meta['final_error_mm'],2),round(meta['final_rotation_deg'],2),flush=True)
            continue
        dst=dest/f'{i}.npz'
        if not dst.exists():
            shutil.copy(ck,dest/ck.name)
            shutil.copy(ck.with_suffix('.npz'),dst.with_suffix('.part'))
            dst.with_suffix('.part').rename(dst)
 print('END',time.ctime(),len(list(dest.glob('*.npz'))),rc,flush=True)
if __name__=='__main__':
 if len(sys.argv)>1:
    run(sys.argv[1],*[list(map(int,r.split(','))) for r in sys.argv[2:]])
 else:
    for k in [101,151]:
        ids=list(range(k,k+50))
        while any(not (plans/f'{i}.json').exists() for i in ids):
            if Path('solve.done').exists():raise RuntimeError('missing plan')
            time.sleep(1)
        run(f'initial{k}_',ids[:25],ids[25:])

