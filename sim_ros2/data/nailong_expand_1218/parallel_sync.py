import time,json,subprocess,sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import shlex
prefix=shlex.split("""rsync -rt --partial --timeout=120 --chmod=D700,F600 -e 'ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 -o ForwardAgent=no -o ServerAliveInterval=20'""")
stage="219.223.251.229:/home/ysy/CGxi/datasets/.c6_nailong_20261218.incoming/"
root=Path('out')
ids=json.loads((root/'gr00t/data/train/meta/source_ids.json').read_text())
def files_for(i):
    j=ids.index(i)
    path=f'episode_{j:06d}'
    d='gr00t/data/train/'
    yield d+f'data/chunk-000/{path}.parquet'
    for view in ['beam','right_wrist']:
        yield d+f'videos/chunk-000/observation.images.{view}/{path}.mp4'
        yield f'simulation/dual_rgb/{view}/{i}.mp4'
    for ext in ['json','npz']:yield f'simulation/dual_rgb/sync/{i}.'+ext
    yield f'simulation/pick_200/{i}.json'
def batch(slot):
    togo={i for i in range(101,201) if i%4==slot}
    while togo:
        batch=[i for i in sorted(togo) if all((root/f).is_file() for f in files_for(i))][:5]
        if not batch:
            time.sleep(4);continue
        paths=[f for i in batch for f in files_for(i)]
        proc=subprocess.run(prefix+['--files-from=-','--stats','out/',stage],input=''.join(f+'\n' for f in paths),capture_output=True,text=True)
        if proc.returncode:
            print('RETRY',slot,proc.stderr[-300:],flush=True);time.sleep(10);continue
        togo-=set(batch)
        print(time.strftime('%T'),'slot',slot,'synced',batch,'left',len(togo),proc.stdout.splitlines()[-2],flush=True)
    return slot
# Wait for predecessor rsync to finish before touching overlapping files.
while Path('/proc/1662625/stat').exists():
    try:
        if Path('/proc/1662625/stat').read_text().split()[2]=='Z':break
    except FileNotFoundError:break
    time.sleep(1)
with ThreadPoolExecutor(max_workers=4) as ex:
    print('COMPLETE',list(ex.map(batch,range(4))),flush=True)
