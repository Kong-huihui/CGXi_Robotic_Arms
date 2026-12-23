"""Try alternative offline approaches in independent environments. Keep one full passing recording per pose."""
import os,sys,subprocess,shutil,time,hashlib,json,random
from pathlib import Path
from collections import defaultdict
root=Path(__file__).resolve().parent
os.chdir(root)
P=(root/'out/simulation/pick_200').resolve()
B=root/'baked'
def left(ids):return [i for i in ids if not (B/f'{i}.npz').exists()]
def run(roundno):
    rng=random.Random(91218+roundno)
    missed=left(range(101,201))
    if not missed:return
    assert all(i<=160 for i in missed),missed
    n=min(7,50//len(missed))
    print('RETRY',roundno,len(missed),missed,'per ID',n, time.ctime(),flush=True)
    variants=[]; args=[]
    folder=root/f'variant_{roundno}'
    folder.mkdir(exist_ok=True)
    for i in missed:
        if i<=136:
            options=[(45,-1.5),(46.5,-2.3),(47,-2.45),(45.1,-1.75),(45.5,-2),(46,-2.15),(46.75,-2.3),(44.8,-1.6),(46,-1.75),(45.5,-1.5)]
        else:
            options=[(30,11),(28,9.5),(26,9.5),(28,10.2),(27,10),(29,10),(27,9.5),(29.5,11),(26.5,10),(30,10.5)]
        used=set()
        for plan in [P/f'{i}.json',*root.glob(f'plans_rep1_*/{i}.json'),*root.glob(f'variant_*/*{i}.json')]:
            if not plan.exists():continue
            d=json.loads(plan.read_text());used.add((d['head_offset_mm'],d['height_offset_mm']))
        options.sort(key=lambda p:p in used)
        if roundno>2:
            rng.shuffle(options)
            options.sort(key=lambda p:p in used)
        for k,(x,z) in enumerate(options[:n],1):
            a=k*1000+i
            variants.append(a);args.append(f'{a},{x},{z}')
    args=[s for s in args if not (folder/(s.split(",")[0]+".json")).is_file()]
    if args:subprocess.run(['bash','solve_variants.sh',*args],env=dict(os.environ,PLAN_DIR=str(folder)),check=True)
    variants=[a for a in variants if (folder/f'{a}.json').is_file()]
    assert {v%1000 for v in variants}==set(missed)
    rng.shuffle(variants)
    params=[];groups=[]
    for j,g in enumerate((variants[::2],variants[1::2])):
        if not g:continue
        name=f'v{roundno}_{j}'
        params.extend([name,' '.join(map(str,g)),str(folder)])
        groups.append((name,g))
    rc=subprocess.run(['bash','pair.sh',*params],env=dict(os.environ,EXTRA_PLANS='1')).returncode
    choices=defaultdict(list)
    for name,g in groups:
        text=Path(f'test_{name}.log').read_text()
        out=Path(text.split('ROS_SIM_OUTPUT ')[1].splitlines()[0])
        for a in g:
            i=a%1000;ck=out/f'{a}.json'
            if not ck.exists():
                print('Incomplete',name,a,text[-340:]);continue
            c=json.loads(ck.read_text())
            plan=folder/f'{a}.json'
            assert i==c['id'] and hashlib.sha256(plan.read_bytes()).hexdigest()==c['plan_sha256']
            if c['passed']:
                assert all(c['checks'].values()) and not c['unexpected'] and c['missed_steps']==0
                choices[i].append((c['final_error_mm']+c['final_rotation_deg']+c['carry_max_deg']*.3,plan,ck))
            else:
                print('fail',a,[k for k,v in c['checks'].items() if not v],round(c['rest_residual_mm'],3),flush=True)
    for i,options in choices.items():
        err,plan,ck=min(options)
        assert not (B/f'{i}.npz').exists()
        pending=P/f'{i}.pending'
        shutil.copy(plan,pending);pending.replace(P/f'{i}.json')
        shutil.copy(ck,B/f'{i}.json')
        shutil.copy(ck.with_suffix('.npz'),B/f'{i}.part')
        (B/f'{i}.part').replace(B/f'{i}.npz')
        print('ACCEPTED',i,plan.name,'of',len(options),flush=True)
    print('ROUND_END',roundno,rc,'remaining',left(range(101,201)),time.ctime(),flush=True)
if __name__=='__main__':
    while 'END ' not in Path('rep1.log').read_text():
        if 'Traceback' in Path('rep1.log').read_text():raise RuntimeError('review rep1')
        time.sleep(3)
    for r in range(int(sys.argv[1]) if len(sys.argv)>1 else 2,7):
        run(r)
    assert not left(range(101,201))

