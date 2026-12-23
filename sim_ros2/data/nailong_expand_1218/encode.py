from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import time
from pathlib import Path
from render import process as replay
from trainrender import process as training
def render_one(i):
 if not Path(f'signals/{i}.npz').exists():training(i)
 if not Path(f'out/simulation/dual_rgb/sync/{i}.json').exists():replay(i)
with ThreadPoolExecutor(max_workers=3) as ex:
 tasks={};seen=set()
 while len(seen)<100 or tasks:
    for j in list(tasks):
        if tasks[j].done():
            tasks.pop(j).result()
            seen.add(j)
    for f in sorted(Path('baked').glob('*.npz')):
        i=int(f.stem)
        if i not in tasks and i not in seen and len(tasks)<3:
            assert i>100
            tasks[i]=ex.submit(render_one,i)
    if tasks:wait(tasks.values(),timeout=1,return_when=FIRST_COMPLETED)
    else:time.sleep(2)
print('FINISHED',len(seen))
