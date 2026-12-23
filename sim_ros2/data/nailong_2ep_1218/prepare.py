"""Freeze two before/after comparisons before loading any new policy."""
import csv, json, math, re, shutil
from pathlib import Path

prev = Path('../nailong_rank_1218')
ds = Path('../c6_nailong_20261218')
poses = (ds / 'simulation/beam_camera_200').resolve()
demo = list(csv.DictReader((poses / 'poses.csv').open()))
layouts = json.loads((prev / 'layout.json').read_text())
ids = {s: set(json.loads((ds / 'gr00t/data' / s / 'meta/source_ids.json').read_text()))
       for s in ('train','validation')}
assert len(ids['train']) == 190 and len(ids['validation']) == 10
assert not ids['train'] & ids['validation'] and ids['train'] | ids['validation'] == set(range(1,201))
xy = [(float(p['dx_mm']),float(p['inward_mm'])) for p in demo]
old = [(p['dx_mm'],p['inward_mm']) for p in layouts['cases']]
# The 12 test configurations are paired by orientation, with new XY centers
# in holes in the expanded training, validation and previous evaluation set.
fresh = [(3,38.35),(-27,57.65),(39.36,103),(-33,134.35),
         (-39.36,25),(27,6.35),(39.36,39),(3,70.35),(-27,89.65),
         (33,57.65),(-3,153.65),(-3,121.65)]
assert len(set(xy + old + fresh)) == 224
for group, positions in [('repeat',old),('fresh',fresh)]:
    out = Path(group)
    out.mkdir(exist_ok=True)
    data = json.loads((prev / 'layout.json').read_text())
    for i,(c,(x,y)) in enumerate(zip(data['cases'],positions)):
        assert abs(x)<=40 and 0<=y<=160 and abs(c['edge_deg'])<=15
        dist = {s:min(math.dist((x,y),xy[k-1]) for k in group_ids) for s,group_ids in ids.items()}
        if group == 'fresh':
            dist['previous_eval'] = min(math.dist((x,y),p) for p in old)
        assert min(dist.values())>7
        text=(prev / c['scene']).read_text()
        if group=='fresh':
            def move(m):
                a,b,z=map(float,m[1].split(','))
                return f"double3 xformOp:translate = ({a+(x-c['dx_mm'])/1000}, {b+(y-c['inward_mm'])/1000}, {z})"
            text,n=re.subn(r'double3 xformOp:translate = \(([^)]+)\)',move,text)
            assert n==5
        (out / c['scene']).write_text(text)
        c.update(dx_mm=x,inward_mm=y,x_mm=x-17,y_mm=y-335,nearest_mm=dist)
    (out / 'layout.json').write_text(json.dumps(data,indent=2)+'\n')
    print(group,'min distance',min(min(c['nearest_mm'].values()) for c in data['cases']))
    for name in ['closed_loop.py','feed.py','analyze.py','sim_worker.sh','panels.py','render_cases.py']:
        shutil.copyfile(prev / name, out / name)
    compare = (prev/'compare.py').read_text().replace('c6_nailong_20261217_4ep/eval_1218/', 'c6_nailong_20261218_4ep/eval_2ep/')
    compare = compare.replace('[16077,8039,12058,4020,14067,10048,6029,2010]','map(int,sys.argv[2:])')
    (out/'compare.py').write_text(compare)
    launch = (prev/'rank.sh').read_text().replace(str(prev.resolve()),str(out.resolve())).replace('../../../.isaacsim-local','../../../../.isaacsim-local').replace('compare.py "$slot"','compare.py "$slot" "$@"')
    (out/'rank.sh').write_text(launch)
    if group=='repeat':
        for seed in (42,99):
            src=prev/f'm16077_{seed}'
            link=out/src.name
            if not link.exists():link.symlink_to(Path('..') / src, target_is_directory=True)
            assert link.resolve()==src.resolve()

for filename,source in [('compare_policy.py',prev),('policy_eval.py',Path('../nailong_unseen_1218'))]:
    code = (source / filename).read_text().replace('datasets/c6_nailong_20261217','datasets/c6_nailong_20261218')
    code = code.replace("assert step in steps", "assert step in [16077, *steps]")
    code = code.replace("path=root.parent/f'checkpoint-{step}'", """path=(root.parent.parent/'c6_nailong_20261217_4ep' if step==16077 else root.parent)/f'checkpoint-{step}'""")
    Path(filename).write_text(code)
