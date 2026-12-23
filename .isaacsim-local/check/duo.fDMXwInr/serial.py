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
while Path('/proc/1615114').exists() and str(D/'bake.py').encode() in Path('/proc/1615114/cmdline').read_bytes(): time.sleep(3)
gather()
for j in [1,2,3,4,5,6,7,8,9,10,11,0]:
 g=groups[j]
 if (D/'pause').exists():break
 if all((D/'baked'/('%02d.npz'%i)).exists() for i in g):continue
 print('STARTING',j,g,flush=True)
 r=subprocess.run(['bash',str(D/'parallel.sh'),'g%db'%j,' '.join(map(str,g)),str(plans.resolve())])
 print('RC',r.returncode,flush=True)
 gather()
