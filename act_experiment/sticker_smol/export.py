"""Build a lossless LeRobot v2.1 copy from simulator records without any pose or XY input fields."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json,time,os,hashlib,sys
import numpy as np
import cv2
import datasets
from lerobot.datasets.lerobot_dataset import LeRobotDatasetMetadata,LeRobotDataset
from lerobot.datasets.utils import get_hf_features_from_features,write_info
from lerobot.datasets.compute_stats import get_feature_stats
import torch
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'run'
REPO='local/CGXi_right_plush_100'
TARGET=OUT/'CGXi_right_plush_100'
tmp=OUT/'building'
CAM=['observation.images.overhead','observation.images.right_wrist']
NAMES=[f'right_j{i}_deg' for i in range(1,7)]+['jaw_gap_mm']
FEATURES={k:dict(dtype='float32',shape=(7,),names=NAMES) for k in ('observation.state','action')}
FEATURES.update({k:dict(dtype='image',shape=(160,256,3),names=['height','width','channels']) for k in CAM})
def read(p):return json.loads(p.read_text())
def sha(p):
    with p.open('rb') as stream:
        h=hashlib.sha256()
        while chunk:=stream.read(2**20):h.update(chunk)
        return h.hexdigest()
def source(i):return ROOT/'data'/f'episode_{i:03d}'
def encode(rgb):
    ok,img=cv2.imencode('.png',cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR),[cv2.IMWRITE_PNG_COMPRESSION,1])
    assert ok
    return {'bytes':img.tobytes(),'path':None}
def assemble():
    if TARGET.exists():return
    if tmp.is_dir():
        meta=LeRobotDatasetMetadata(REPO,root=tmp)
    else:
        meta=LeRobotDatasetMetadata.create(REPO,20,FEATURES,root=tmp,robot_type='cgxi_c6_right_sim',use_videos=False)
    features=get_hf_features_from_features(meta.features)
    pool=ThreadPoolExecutor(max_workers=2)
    for i in range(meta.total_episodes,100):
        src=source(i)
        deadline=time.monotonic()+1200
        if not src.exists():print('WAIT',i)
        while not src.exists():
            if time.monotonic()>deadline:raise TimeoutError(i)
            time.sleep(2)
        m=read(src/'episode.json')
        assert m['id']==i and m['success'] and m['fps']==20 and m['arm']=='right' and m['views']==['Overhead','Right wrist']
        task=m['task']
        if meta.get_task_index(task) is None:meta.add_task(task)
        n=m['steps']
        rgb=np.load(src/'rgb.npy',mmap_mode='r')
        assert rgb.shape==(n,2,160,256,3) and rgb.dtype==np.uint8
        idx=np.arange(n,dtype='int64')
        with np.load(src/'signals.npz') as f:
            data={'timestamp':f['time_s'].astype('f'),'frame_index':idx,'episode_index':np.full(n,i,dtype='int64'),
                  'index':idx+meta.total_frames,'task_index':np.full(n,meta.get_task_index(task),dtype='int64'),
                  'observation.state':f['state'],'action':f['action']}
        stats={k:get_feature_stats(v,0,v.ndim==1) for k,v in data.items()}
        for j,k in enumerate(CAM):
            pixels=rgb[:,j]
            sample=pixels[::8,::2,::2,:].astype(np.float32)/255.
            stats[k]={a:(v if a=='count' else v[:,None,None]) for a,v in get_feature_stats(sample,(0,1,2),False).items()}
            data[k]=list(pool.map(encode,pixels))
        table=datasets.Dataset.from_dict(data,features=features,split='train')
        output=tmp/meta.get_data_file_path(ep_index=i)
        output.parent.mkdir(exist_ok=True,parents=True)
        table.to_parquet(output)
        meta.save_episode(i,n,[task],stats)
        print('PACKED',i,n,output.stat().st_size)
        del table,rgb,data
    pool.shutdown()
    assert meta.total_tasks==5 and meta.total_episodes==100
    prompts={};splits={'train':[],'validation':[]}
    for i in range(100):
        m=read(source(i)/'episode.json')
        splits[m['split']].append(i)
        prompts[m['kind']]={'task':m['task'],'task_zh':m['task_zh']}
    assert len(splits['train'])==90 and len(splits['validation'])==10
    for k,d in [('prompts',prompts),('split_ids',splits)]:
        (tmp/f'{k}.json').write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
    (tmp/'README.md').write_text((ROOT/'dataset.md').read_text())
    tmp.rename(TARGET)
def check():
    import pyarrow.parquet as pq
    from collections import Counter
    ds=LeRobotDataset(REPO,root=TARGET,download_videos=False)
    assert ds.num_episodes==100 and len(ds.meta.tasks)==5
    splits=read(TARGET/'split_ids.json')
    kv=[]
    samples=0
    for i in range(100):
        src=source(i)
        m=read(src/'episode.json')
        assert i in splits[m['split']]
        assert m['task']==ds.meta.tasks[i%5]
        assert m['success'] and m['center_error_mm']<=50 and m['support'] and m['release'] and m['stable']
        assert m['min_clearance_mm'][0]>10 and m['min_clearance_mm'][1]>20 and m['contact_table']==0
        assert m['physics_steps']==m['steps']*12 and m['held_lift_steps']>=4 and m['lift_mm']>55
        assert np.linalg.norm(np.array(m['start_center'][:2])-[-.045,-.272])<=.1
        assert np.linalg.norm(np.array(m['final_center'][:2])-[.205,-.272])<=.05
        item=ds[samples]
        assert item['task']==m['task'] and all(list(item[k].shape)==[3,160,256] for k in CAM)
        tbl=pq.read_table(TARGET/ds.meta.get_data_file_path(i))
        with np.load(src/'signals.npz') as f:
            for k,label in [('observation.state','state'),('action','action')]:
                v=f[label]
                assert v.shape==(m['steps'],7) and np.isfinite(v).all()
                np.testing.assert_array_equal(v,np.array(tbl[k].to_pylist(),dtype='f'))
            assert (np.abs(np.diff(f['action'][:,:6],axis=0))*20).max()<38.01
            np.testing.assert_allclose(f['time_s'],np.arange(m['steps'])/20)
        rgb=np.load(src/'rgb.npy',mmap_mode='r')
        for j,k in enumerate(CAM):
            np.testing.assert_array_equal((item[k].permute(1,2,0).numpy()*255).round().astype('uint8'),rgb[0,j])
            for t in [m['steps']//2,m['steps']-1]:
                view=cv2.imdecode(np.frombuffer(tbl[k][t].as_py()['bytes'],np.uint8),1)
                np.testing.assert_array_equal(view[:,:,::-1],rgb[t,j])
        samples+=m['steps']
        kv.append(m)
    assert len(ds)==samples and len({tuple(m['start_center'][:2]) for m in kv})==100
    by_kind=Counter(m['kind'] for m in kv)
    assert len(by_kind)==5 and set(by_kind.values())=={20}
    for k,n in [('train',18),('validation',2)]:
        assert all(t==n for t in Counter(m['kind'] for m in kv if m['split']==k).values())
    errors=np.array([m['center_error_mm'] for m in kv])
    summary=dict(episodes=100,by_pose=by_kind,steps=samples,images=2*samples,seconds=samples/20,train=90,validation=10,
        min_lift_mm=min(m['lift_mm'] for m in kv),median_center_error_mm=float(np.median(errors)),
        max_center_error_mm=float(errors.max()),clearance_lower_bounds_mm=np.min([m['min_clearance_mm'] for m in kv],axis=0).tolist(),
        status='Demonstrations generated by an IK teacher in Isaac Sim. No learned policy success implied.')
    (OUT/'verified.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    (OUT/'dataset.sha256').write_text(''.join(f"{sha(p)}  {p.relative_to(OUT)}\n" for p in sorted(TARGET.rglob('*')) if p.is_file()))
    print('VALID',summary)
if __name__=='__main__':
    cv2.setNumThreads(1)
    datasets.disable_progress_bars()
    torch.set_num_threads(1)
    assemble()
    check()
