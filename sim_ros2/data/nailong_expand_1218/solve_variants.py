import sys,json,traceback,time
from pathlib import Path
from sim_ros2 import plan_table_batch as mod
root=Path(__file__).resolve().parent
mod.SCENES=root/'out/simulation/beam_camera_200'
import os
plans=Path(os.environ.get('PLAN_DIR',root/'out/simulation/pick_200'))
jobs=json.loads((root/'jobs.json').read_text())
settings=mod.load_settings()
planner=mod.Planner()
for arg in sys.argv[1:]:
 v=arg.split(',')
 key=int(v[0]);i=key%1000
 s=settings[jobs[i-101]['source']]
 row=planner.rows[i-1]
 assert i==row['id']
 x,z=(map(float,v[1:]) if len(v)>1 else (s['head_offset_mm'],s['height_offset_mm']))
 try:
    start=time.time()
    d=planner.solve(row,s['pitch_deg'],x,z,s['grip_gap_mm'])
    dst=plans/f'{key}.json'
    tmp=dst.with_suffix('.tmp')
    tmp.write_text(json.dumps(d,separators=(',',':'),allow_nan=False))
    tmp.replace(dst)
    print('PLAN',i,x,z,round(time.time()-start,1),flush=True)
 except Exception as e:
    print('FAILED',i,repr(e),flush=True)
    traceback.print_exc()

