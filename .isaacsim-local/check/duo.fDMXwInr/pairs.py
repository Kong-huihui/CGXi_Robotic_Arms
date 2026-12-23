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

while Path('/proc/1616860').exists() and str(D/'serial.py').encode() in Path('/proc/1616860/cmdline').read_bytes(): time.sleep(2)
def run(ids):
 args=[]
 for j in ids:
  g=groups[j]
  if all((D/'baked'/('%02d.npz'%i)).exists() for i in g):continue
  args+=['g%dc'%j,' '.join(map(str,g)),str(plans.resolve())]
 if args:
  print('STARTING',ids,args,flush=True)
  p=subprocess.Popen(['bash',str(D/'pair.sh'),*args])
  while p.poll() is None:
   time.sleep(5)
   if any('Simulation App Shutting Down' in x.read_text() for x in [D/('test_g%dc.log'%j) for j in ids] if x.exists()):gather()
  print('RC',p.returncode,flush=True)
  gather()
gather()
for ids in [[2,3],[4,5],[6,7],[8,9],[10,11]]:
 if (D/'stop_pair').exists():break
 run(ids)
