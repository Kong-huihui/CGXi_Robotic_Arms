from traininput import frames,root,rows
from pathlib import Path
import time,os,sys,subprocess,json,hashlib
import numpy as np
val=[7,14,21,33,49,58,64,76,90,97]
train=[i for i in range(1,201) if i not in val]
data=Path('out/gr00t/data')
def process(i):
 key='%02d'%i
 split,ids=('train',train) if i in train else ('validation',val)
 j=ids.index(i)
 ds=data/split
 check=json.loads(Path(f'baked/{key}.json').read_text())
 plan=root/f'pick_200/{key}.json'
 assert check['passed'] and check['plan_sha256']==hashlib.sha256(plan.read_bytes()).hexdigest()
 raw=json.loads(plan.read_text())
 ps=raw['points']
 n=next(idx for idx,p in enumerate(ps) if p['phase'] in ('recover','rest'))
 assert n==1444 and all(p['phase'] in ('recover','rest') for p in ps[n:])
 a=frames(i)[:n]
 f=np.load(f'baked/{key}.npz')
 names=f['names'].tolist()
 assert names[:6]==[f'G6_joint{k}' for k in range(1,7)]
 links=f['links'].tolist()
 pad=[links.index('RightArm/AG105_'+side+'Pad') for side in ['Left','Right']]
 xyz=f['arm'][:3*n:3,pad,:3]
 gap=(np.linalg.norm(xyz[:,0]-xyz[:,1],axis=1)-.015)*1000
 states=np.c_[np.rad2deg(f['dof'][:3*n:3,:6].astype(float)),gap].astype('f')
 actions=np.array([[*p['joints_deg'],p['gap_mm']] for p in ps[:n]],dtype='f')
 assert len(a)==n and np.isfinite(states).all() and states.shape==actions.shape==(n,7)
 err=np.abs(states-actions).max(0)
 print('STATE',key,err.round(2),flush=True)
 assert np.max(err[:6])<6 and err[6]<12
 subprocess.run(['bash','trainvideo.sh','train'+key,rows[i]['face']],input=a.tobytes(),check=True)
 paths=[]
 for label,view in [('beam','beam'),('wrist','right_wrist')]:
  video=Path('video')/f'train{key}-{label}.mp4'
  dest=ds/'videos/chunk-000'/('observation.images.'+view)/f'episode_{j:06d}.mp4'
  dest.parent.mkdir(parents=True,exist_ok=True)
  r=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=width,height,nb_frames,r_frame_rate,time_base:packet=pts,duration','-of','json',str(video)]))
  st=r['streams'][0]
  assert st['width']==st['height']==256 and st['r_frame_rate']=='20/1' and int(st['nb_frames'])==n
  tick=int(st['time_base'].split('/')[1])//20
  assert len(r['packets'])==n and all(z['pts']==t*tick and z['duration']==tick for t,z in enumerate(r['packets']))
  paths.append((video,dest))
 tmp=Path('video')/(key+'.npz')
 np.savez_compressed(tmp,state=states,action=actions,src=i,episode_index=j,split=split)
 for video,dest in paths:video.replace(dest)
 tmp.replace(Path('signals')/(key+'.npz'))
 print('TRAIN',i,split,j,time.strftime('%H:%M:%S'),flush=True)
if __name__=='__main__':
 Path('signals').mkdir(exist_ok=True)
 while True:
  done={int(p.stem) for p in Path('signals').glob('*.npz')}
  if len(done)==100:break
  todo=sorted({int(p.stem) for p in Path('baked').glob('*.npz')}-done)
  if not todo:time.sleep(4)
  for i in todo:process(i)

