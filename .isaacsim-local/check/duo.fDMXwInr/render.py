import json,subprocess,os,time,hashlib,sys,shutil
from pathlib import Path
from input import frames,rows,root
import numpy as np
dest=root/'dual_rgb'
for folder in ['beam','right_wrist','sync']:
 (dest/folder).mkdir(exist_ok=True,parents=True)
def sha(file):return hashlib.sha256(file.read_bytes()).hexdigest()
def process(i):
 key='%02d'%i
 check=json.loads(Path(f'baked/{key}.json').read_text())
 plan=root/f'pick_100/{key}.json'
 raw=json.loads(plan.read_text())
 assert check['passed'] and check['plan_sha256']==sha(plan) and check['id']==i
 assert all(point['issue_ms']==50*(j+1) for j,point in enumerate(raw['points']))
 face=rows[i]['face']
 a=frames(i);n=len(a)
 assert len(raw['points'])*3==2*n
 f1=Path(f'video/{key}-beam.mp4');f2=Path(f'video/{key}-wrist.mp4')
 if i!=2 or not f1.exists() or not f2.exists():
  subprocess.run(['bash','one.sh',key,face],input=a.tobytes(),check=True)
 vids={}
 for view,f in [('beam',f1),('right_wrist',f2)]:
  result=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height,nb_frames,time_base,codec_name,r_frame_rate:packet=pts,duration','-of','json',str(f)]))
  stream=result['streams'][0]
  assert stream['width']==424 and stream['height']==240 and stream['codec_name']=='h264' and stream['r_frame_rate']=='30/1' and int(stream['nb_frames'])==n
  ticks=int(stream['time_base'].split('/')[1])//30
  assert len(result['packets'])==n and all(r['pts']==j*ticks and r['duration']==ticks for j,r in enumerate(result['packets']))
  thumb=subprocess.check_output(['ffmpeg','-v','error','-xerror','-threads','2','-i',str(f),'-filter_threads','1','-vf','scale=64:36','-pix_fmt','rgb24','-f','rawvideo','-'])
  t=np.frombuffer(thumb,'u1').reshape(-1,36,64,3)
  assert len(t)==n and np.ptp(t,axis=(1,2,3)).min()>50 and np.max(abs(np.diff(t[::30].astype(float),axis=0)).mean(axis=(1,2,3)))>1
  vids[view]={'file':view+'/'+key+'.mp4','bytes':f.stat().st_size,'sha256':sha(f)}
 tick=np.arange(n)*8
 cams=np.linalg.inv(a[:,224:256].reshape(-1,2,4,4).astype('d'))
 meta=dict(id=i,simulation_only=True,source='Isaac Sim PhysX replay + offline OpenGL rasterization of USD geometry',fps=30,resolution_wh=[424,240],frames=n,seconds=n/30,points=len(raw['points']),action_hz=20,physics_hz=240,views=vids,check=check)
 tmp=Path('video')/(key+'.npz')
 np.savez_compressed(tmp,physics_tick=tick,time_s=tick/240,latest_issued_point=tick//12-1,beam_to_world=cams[0,0],right_wrist_to_world=cams[:,1],observation_time_s=np.arange(len(raw['points']))/20,issue_time_s=(np.arange(len(raw['points']))+1)/20)
 for view,f in [('beam',f1),('right_wrist',f2)]:
  f.replace(dest/vids[view]['file'])
 tmp.replace(dest/'sync'/(key+'.npz'))
 temp=Path('video')/(key+'.json')
 temp.write_text(json.dumps(meta,indent=2)+'\n')
 temp.replace(dest/'sync'/(key+'.json'))
 print('DONE',key,face,n,sum(v['bytes'] for v in vids.values()),time.strftime('%H:%M:%S'),flush=True)
while True:
 done={int(p.stem) for p in (dest/'sync').glob('*.json')}
 todo=sorted({int(p.stem) for p in Path('baked').glob('*.npz')}-done)
 if len(done)==100:break
 if not todo:
  if Path('end_render').exists():break
  time.sleep(3);continue
 for i in todo:process(i)

