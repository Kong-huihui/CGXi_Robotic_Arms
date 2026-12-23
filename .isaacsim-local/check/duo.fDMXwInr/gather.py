import json,sys,subprocess,time,os,shutil
from pathlib import Path
D=Path(__file__).parent
plans=Path("sim_ros2/preview/pick_100")
groups=list(dict.fromkeys(tuple(c['batch']) for c in json.load(open(plans/'checks.json'))))
groups.sort(key=len,reverse=True)
def gather():
 for log in sorted(D.glob("test_g*.log")):
  lines=log.read_text().splitlines()
  if not lines or "ROS_SIM_OUTPUT" not in lines[0]:continue
  folder=Path(lines[0].split()[1])
  for f in folder.glob('*.npz'):
   if not (folder/(f.stem+'.json')).exists():continue
   if not json.loads((folder/(f.stem+'.json')).read_text())['passed']:continue
   dst=D/'baked'/f.name
   if dst.exists():continue
   shutil.copy(f,dst.with_suffix('.part'))
   shutil.copy(f.with_suffix('.json'),dst.with_suffix('.json'))
   dst.with_suffix('.part').rename(dst)
 print('READY',len(list((D/'baked').glob('*.npz'))),flush=True)

gather();print(groups[6:])
