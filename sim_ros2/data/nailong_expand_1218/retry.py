"""Run additional solves for failed pose IDs, selecting only passing physics recordings."""
import json,os,time,sys,shutil,subprocess,hashlib
from pathlib import Path
import physics
here=Path(__file__).parent.resolve()
os.chdir(here)
def run(label,g1,g2):
    args=[];waves={}
    for k,samples in enumerate([g1,g2]):
        if not samples: continue
        folder=here/f'plans_{label}_{k}'
        folder.mkdir(exist_ok=True)
        ids=[int(x.split(',')[0]) for x in samples]
        assert 0<len(ids)<=25 and len(set(ids))==len(ids)
        assert all(i>100 and not (here/f'baked/{i}.npz').exists() for i in ids)
        planargs=[]
        for i,arg in zip(ids,samples):
            if ',' in arg:planargs.append(arg)
            else:shutil.copy(physics.plans/f'{i}.json',folder/f'{i}.json')
        if planargs:
            subprocess.run(['bash','solve.sh',*planargs],env=dict(os.environ,PLAN_DIR=str(folder)),check=True)
        assert all((folder/f'{i}.json').exists() for i in ids)
        name=f'{label}_{k}'
        args.extend([name,' '.join(map(str,ids)),str(folder)])
        waves[name]=(folder,ids)
    print('START',args,time.ctime(),flush=True)
    rc=subprocess.run(['bash','pair.sh',*args]).returncode
    for name,(folder,ids) in waves.items():
        log=Path(f'test_{name}.log').read_text()
        out=Path(log.split('ROS_SIM_OUTPUT ')[1].splitlines()[0])
        for i in ids:
            target=here/f'baked/{i}.npz'
            if target.exists():continue
            ck=out/f'{i}.json'
            if not ck.exists():
                print('incomplete',i,log[-250:]);continue
            report=json.loads(ck.read_text())
            plan=folder/f'{i}.json'
            assert report['id']==i and report['plan_sha256']==hashlib.sha256(plan.read_bytes()).hexdigest()
            if not report['passed']:
                print('FAIL',i,[key for key,value in report['checks'].items() if not value],report['unexpected'],report['rest_residual_mm'],flush=True)
                continue
            new=physics.plans/f'{i}.pending'
            shutil.copy(plan,new)
            new.replace(physics.plans/f'{i}.json')
            shutil.copy(ck,target.with_suffix('.json'))
            shutil.copy(out/target.name,target.with_suffix('.part'))
            target.with_suffix('.part').rename(target)
            print('PASS',i,name,flush=True)
    print('END',len(list(physics.dest.glob('*.npz'))),time.ctime(),rc,flush=True)
if __name__=='__main__':
    run(sys.argv[1],*[v.split() for v in sys.argv[2:]])

