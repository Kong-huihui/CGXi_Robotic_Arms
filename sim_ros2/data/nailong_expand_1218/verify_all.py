import csv, hashlib, json
from pathlib import Path
import numpy as np
import pyarrow.parquet as pq
R=Path("out")
sim=R/"simulation"
v=sim/"dual_rgb"
def read(p):return json.loads(p.read_text())
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
scenes={int(x['id']):x for x in csv.DictReader((sim/'beam_camera_200/poses.csv').open())}
original={x['id']:x for x in read(sim/'pick_200/checks.json')}
index=[]
for split,num in [('train',190),('validation',10)]:
 ds=R/'gr00t/data'/split
 ids=read(ds/'meta/source_ids.json')
 assert len(ids)==num
 for j,i in enumerate(ids):
  key=f"{i:02d}"
  m=read(v/'sync'/(key+'.json'))
  n=m['frames']
  plan=sim/'pick_200'/(key+'.json')
  for c in [original[i],m['check']]:
   assert c['id']==i and c['passed'] and all(c['checks'].values()) and c['missed_steps']==0 and c['plan_sha256']==digest(plan)
  with np.load(v/'sync'/(key+'.npz')) as z:
   assert np.array_equal(z['physics_tick'],np.arange(n)*8) and np.array_equal(z['time_s'],np.arange(n)/30)
   assert z['right_wrist_to_world'].shape==(n,4,4)
   assert all(np.isfinite(z[f]).all() for f in z.files)
  for view in ('beam','right_wrist'):
   movie=v/view/(key+'.mp4')
   assert digest(movie)==m['views'][view]['sha256']
   assert (ds/f'videos/chunk-000/observation.images.{view}/episode_{j:06d}.mp4').stat().st_size>0
  t=pq.read_table(ds/f'data/chunk-000/episode_{j:06d}.parquet')
  assert len(t)==1444
  np.testing.assert_array_equal(np.stack(t['action'].to_numpy()),np.array([[*p['joints_deg'],p['gap_mm']] for p in read(plan)['points'][:1444]],dtype='f'))
  s=scenes[i]
  index.append([i,split,j,s['face'],s['head'],s['edge_deg'],m['views']['beam']['file'],m['views']['right_wrist']['file'],n,m['fps'],c['final_error_mm']])
assert sorted(i[0] for i in index)==list(range(1,201)) and len(list(R.rglob('*.mp4')))==800
print('Verified',len(index),'frames per view',sum(i[-3] for i in index),'max final mm',max(i[-1] for i in index))
with (v/'index.csv').open('w') as f:
 w=csv.writer(f)
 w.writerow('scene split episode face head edge_deg beam right_wrist frames fps sim_final_error_mm'.split())
 w.writerows(sorted(index))

