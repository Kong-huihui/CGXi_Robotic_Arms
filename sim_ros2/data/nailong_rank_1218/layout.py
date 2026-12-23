from pathlib import Path
import json, re, csv, math
base=Path('../c6_nailong_20261217').resolve()
pose=base/'simulation/beam_camera_100'
rows={int(r['id']):r for r in csv.DictReader((pose/'poses.csv').open())}
assert len(rows)==100
ids={s:json.loads((base/f'gr00t/data/{s}/meta/source_ids.json').read_text()) for s in ('train','validation')}
assert sorted(ids['train']+ids['validation'])==list(range(1,101))
cases=[]
for k,(idx,dx,dy) in enumerate([(3,-30,33),(4,10,63),(2,-10,97),(13,30,129),(48,-30,1),(77,10,1),(1,30,31),(10,-10,65),(35,30,95),(87,-38,113),(12,31,158),(23,-10,159)],1):
    s=rows[idx]
    assert abs(dx)<40 and 0<dy<160
    x,y=dx-17,dy-335
    dist={split:min(math.dist([x,y],[float(rows[i]['x_mm']),float(rows[i]['y_mm'])]) for i in ii) for split,ii in ids.items()}
    assert min(dist.values())>7
    def move(m):
        p,q,z=map(float,m.group(1).split(','))
        return 'double3 xformOp:translate = (%s, %s, %s)'%(p+(x-float(s['x_mm']))/1000,q+(y-float(s['y_mm']))/1000,z)
    a,n=re.subn(r'double3 xformOp:translate = \(([^)]+)\)',move,(pose/s['usd']).read_text())
    assert n==5
    scene=Path(f'new{k}.usda')
    scene.write_text(a.replace('@./layers/',f'@{pose}/layers/'))
    cases.append(dict(id=k,scene=scene.name,dx_mm=dx,inward_mm=dy,x_mm=x,y_mm=y,nearest_mm=dist,face=s['face'],head=s['head'],edge_deg=int(s['edge_deg'])))
# Only the common starting configuration is used.
p=json.loads((base/'simulation/pick_100/03.json').read_text())
data=dict(cases=cases,initial_q_deg=p['initial_q_deg'],initial_gap_mm=p['initial_gap_mm'],goal_mm=[422,-335])
Path('layout.json').write_text(json.dumps(data,indent=2))
print(cases)
