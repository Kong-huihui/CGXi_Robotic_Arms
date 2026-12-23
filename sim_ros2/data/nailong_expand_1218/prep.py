from pathlib import Path
import json,os,time,shutil
import numpy as np
import pyarrow as pa, pyarrow.parquet as pq
path=Path('out/gr00t')
data=path/'data'
val=[7,14,21,33,49,58,64,76,90,97]
train=[i for i in range(1,201) if i not in val]
task="Pick up the yellow plush toy and place it on the white paper."
keys=['joint_%d_deg'%i for i in range(1,7)]+['gripper_gap_mm']
groups={'single_arm':{'start':0,'end':6},'gripper':{'start':6,'end':7}}
views=['beam','right_wrist']
mod={'state':groups,'action':groups,'video':{k:{'original_key':'observation.images.'+k} for k in views},'annotation':{'human.task_description':{'original_key':'task_index'}}}
n=1444
def write(f,a):
 tmp=Path('video')/('meta-'+f.name)
 tmp.write_text(json.dumps(a,indent=2)+'\n' if not isinstance(a,str) else a)
 tmp.replace(f)
for split,ids in [('train',train),('validation',val)]:
 meta=data/split/'meta';meta.mkdir(parents=True,exist_ok=True)
 features={k:{'dtype':'float32','shape':[7],'names':keys} for k in ['action','observation.state']}
 for k in ('timestamp','frame_index','episode_index','index','task_index'):
  features[k]={'dtype':'float32' if k=='timestamp' else 'int64','shape':[1],'names':None}
 for k in views:
  features['observation.images.'+k]={'dtype':'video','shape':[256,256,3],'names':['height','width','channels'],'info':{'video.height':256,'video.width':256,'video.codec':'h264','video.pix_fmt':'yuv420p','video.is_depth_map':False,'video.fps':20,'video.channels':3,'has_audio':False}}
 info=dict(codebase_version='v2.1',robot_type='cgxi_c6_ag105',total_episodes=len(ids),total_frames=n*len(ids),total_tasks=1,total_videos=2*len(ids),total_chunks=1,chunks_size=1000,fps=20,splits={split:f'0:{len(ids)}'},data_path='data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet',video_path='videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4',features=features)
 write(meta/'info.json',info)
 write(meta/'modality.json',mod)
 write(meta/'source_ids.json',ids)
 write(meta/'episodes.jsonl',''.join(json.dumps(dict(episode_index=j,tasks=[task],length=n))+'\n' for j in range(len(ids))))
 write(meta/'tasks.jsonl',json.dumps(dict(task_index=0,task=task))+'\n')
cfg=Path('../../../gr00t_c6/c6_config.py').read_text().replace('"overhead"','"beam"')
write(path/'c6_config.py',cfg)
done={f for f in Path('signals').glob('*.npz') if (data/'train/data/chunk-000'/('episode_%06d.parquet'%train.index(int(f.stem)))).is_file()}
while len(done)<100:
 for f in sorted(Path('signals').glob('*.npz')):
  if f in done:continue
  with np.load(f) as z:
   i,j,k=int(z['src']),int(z['episode_index']),str(z['split'])
   assert i==(train if k=='train' else val)[j]
   dest=data/k/info['data_path'].format(episode_chunk=0,episode_index=j)
   dest.parent.mkdir(exist_ok=True,parents=True)
   idx=np.arange(n,dtype='i8')
   rows={'timestamp':(idx/20).astype('f4'),'frame_index':idx,'episode_index':np.full_like(idx,j),'index':idx+j*n,'task_index':np.zeros_like(idx)}
   for key,src in [('observation.state','state'),('action','action')]:
    v=z[src]
    assert v.shape==(n,7) and v.dtype==np.float32 and np.isfinite(v).all()
    rows[key]=pa.FixedSizeListArray.from_arrays(v.ravel(),7)
   t=pa.table(rows)
   tmp=Path('video')/'temp.parquet'
   pq.write_table(t,tmp)
   assert pq.read_table(tmp).equals(t)
   tmp.replace(dest)
   done.add(f)
   print('PARQUET',i,j,k,len(done),flush=True)
 if len(done)<100:time.sleep(3)

