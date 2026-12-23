"""Held-out open-loop scoring and simulation-only RGB inference over SSH stdio."""
import sys,json,zlib,base64,os,time
from pathlib import Path
import numpy as np
import torch
from gr00t.policy.gr00t_policy import Gr00tPolicy
from gr00t.data.dataset.lerobot_episode_loader import LeRobotEpisodeLoader
from gr00t.data.embodiment_tags import EmbodimentTag
root=Path(__file__).resolve().parent
ds=Path('datasets/c6_nailong_20261218/gr00t/data')
step=int(sys.argv[1])
tag=EmbodimentTag.NEW_EMBODIMENT
policy=Gr00tPolicy(tag,str(root.parent/f'checkpoint-{step}'),device='cuda:0')
cfg=policy.get_modality_config()
keys=['single_arm','gripper']
cams=['beam','right_wrist']
assert cfg['video'].modality_keys==cams and list(cfg['action'].delta_indices)==list(range(16))
text=json.loads((ds/'train/meta/tasks.jsonl').read_text())['task']
print('Loaded',step,policy.model.action_head.num_inference_timesteps,flush=True)
def predict(img,states):
    obs={'video':{k:img[:,i,None] for i,k in enumerate(cams)},
         'state':{'single_arm':states[:,None,:6],'gripper':states[:,None,6:]},
         'language':{policy.language_key:[[text] for _ in states]}}
    y,_=policy.get_action(obs)
    act=np.concatenate([y[k] for k in keys],-1)
    assert act.shape==(len(states),16,7) and np.isfinite(act).all()
    return act
def score():
    ids=json.loads((ds/'validation/meta/source_ids.json').read_text())
    assert len(ids)==10 and set(ids).isdisjoint(json.loads((ds/'train/meta/source_ids.json').read_text()))
    loader=LeRobotEpisodeLoader(ds/'validation',cfg,decoder_kwargs={'num_ffmpeg_threads':1})
    steps=np.arange(0,1444,16)
    logs=[]
    torch.manual_seed(42)
    for i,idx in enumerate(ids):
        df=loader.load_episode(i,select_frames=lambda _:steps)
        assert len(df)==1444 and df['language.'+policy.language_key].iloc[0]==text
        state,truth=[np.concatenate([np.stack(df[f'{mod}.{k}']) for k in keys],1).astype('f') for mod in ['state','action']]
        rgb=np.stack([np.stack([np.asarray(df['video.'+k].iloc[t]) for k in cams]) for t in steps])
        pred=np.concatenate([predict(rgb[j:j+32],state[steps[j:j+32]]) for j in range(0,len(steps),32)]).reshape(-1,7)[:1444]
        logs.append((state,truth,pred))
        err=np.abs(pred-truth)
        print('VAL',idx,err[:,:6].mean(),err[:,6].mean(),flush=True)
    data=np.array(logs)
    np.savez_compressed(root/f'val{step}.npz',ids=ids,state=data[:,0],truth=data[:,1],pred=data[:,2])
    print('VAL_DONE',flush=True)
if 'score' in sys.argv:score()
if 'serve' in sys.argv:
    print('CGXI_READY',flush=True)
    for line in sys.stdin:
        v=json.loads(line)
        if 'seed' in v:torch.manual_seed(int(v['seed']))
        im=np.frombuffer(zlib.decompress(base64.b64decode(v['rgb'])),dtype=np.uint8).reshape(-1,2,256,256,3).copy()
        a=predict(im,np.array(v['state'],dtype='f'))
        print('CGXI_RESULT '+json.dumps(a.tolist(),separators=(',',':'),allow_nan=False),flush=True)

