"""Pixelwise check of every stored camera frame and the CLI-accessible dataset."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import cv2,numpy as np,pyarrow.parquet as pq,json
from collections import Counter
root=Path(__file__).resolve().parent
out=root/'run'
target=out/'CGXi_right_plush_100'
split=json.loads((target/'split_ids.json').read_text())
tasks={m['task_index']:m['task'] for m in map(json.loads,(target/'meta/tasks.jsonl').read_text().splitlines())}
assert len(tasks)==5 and len(set(tasks.values()))==5
cv2.setNumThreads(1)
def check(i):
    d=root/f'data/episode_{i:03}'
    record=json.loads((d/'episode.json').read_text())
    t=pq.read_table(target/f'data/chunk-000/episode_{i:06}.parquet',use_threads=False)
    assert set(t.column_names)=={'timestamp','index','task_index','frame_index','episode_index','observation.state','action','observation.images.overhead','observation.images.right_wrist'}
    assert len(t)==record['steps'] and set(t['episode_index'].to_pylist())=={i}
    assert all(tasks[k]==record['task'] for k in t['task_index'].to_pylist())
    a=np.load(d/'rgb.npy',mmap_mode='r')
    for j,k in enumerate(['observation.images.overhead','observation.images.right_wrist']):
        for f,img in enumerate(t[k]):
            frame=cv2.imdecode(np.frombuffer(img.as_py()['bytes'],np.uint8),cv2.IMREAD_COLOR)
            if not np.array_equal(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB),a[f,j]):
                raise RuntimeError((i,j,f))
    return len(t)*2
with ThreadPoolExecutor(max_workers=3) as pool:
    counts=list(pool.map(check,range(100)))
status=dict(episodes=len(counts),lossless_image_comparisons=sum(counts),mismatches=0)
(out/'image_audit.json').write_text(json.dumps(status,indent=2)+'\n')
print(status)
