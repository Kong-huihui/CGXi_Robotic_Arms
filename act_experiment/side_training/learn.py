"""LeRobot ACT training for the 16 upright and 5 side-lying trajectories."""
import argparse
from importlib.metadata import version
from pathlib import Path
import hashlib
import json
import math
import os
import sys
import time
import numpy as np
import torch

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent))
import experiment as act
from episodes import summarize

RUN=ROOT/"results"
TRAIN=[*range(16),*range(20,25)]
VAL=list(range(16,20))


def folder(i):
    return (act.DATA if i<20 else ROOT/"data")/f"episode_{i:02d}"


def check(i):
    d=folder(i)
    meta=json.loads((d/"episode.json").read_text())
    n=540 if i<20 else 680
    assert meta["episode"]==i and meta["split"]==("train" if i in TRAIN else "val")
    assert meta["steps"]==n and meta["success"] and meta["goal"]==[.205,-.272]
    assert meta["fps"]==20 and meta["physics_hz"]==240 and meta["grip_percent"]==20
    assert meta["cameras"]==["Overhead","Left wrist","Right wrist"]
    rgb=np.load(d/"rgb.npy",mmap_mode="r")
    assert rgb.shape==(n,3,160,256,3) and rgb.dtype==np.uint8
    with np.load(d/"signals.npz") as z:
        state,action=z["state"],z["action"]
        assert state.shape==action.shape==(n,14)
        assert np.isfinite(state).all() and np.isfinite(action).all()
        assert np.allclose(z["time_s"],np.arange(n)/20)
        if i>=20:
            from types import SimpleNamespace
            assert meta["start"]!=[-.148,-.272] and meta["side"]
            verified=summarize(SimpleNamespace(**meta),z["pose"],z["touch"],z["final"],z["final_gap"])
            assert verified["success"] and verified["placement_error_mm"]==meta["placement_error_mm"]
            assert np.all(np.median(z["force_N"][260:370,:2],axis=0)>1)
            assert np.all(np.median(z["force_N"][460:580,2:],axis=0)>1)
            for frames in rgb[::30].transpose(1,0,2,3,4):
                assert np.max(np.abs(np.diff(frames.astype(float),axis=0)).mean((1,2,3)))>1
    return meta,rgb,state,action


def data():
    images,states,labels,ends,records=[],[],[],[],[]
    dev=act.DEVICE
    count=0
    for i in TRAIN:
        meta,rgb,state,action=check(i)
        records.append(meta)
        images.append(torch.from_numpy(act.resize(rgb)).to(dev))
        states.append(torch.from_numpy(state).to(dev))
        labels.append(torch.from_numpy(action).to(dev))
        count+=len(state)
        ends.extend([count]*len(state))
    assert len({m["instruction"] for m in records})==1
    assert len({tuple(m["start"]) for m in records if m.get("side")})==5
    assert count==12040 and set(TRAIN).isdisjoint(VAL+[25])
    return torch.cat(images),torch.cat(states),torch.cat(labels),torch.tensor(ends,device=dev),records


class CachedBackbone(torch.nn.Module):
    """Reuse frozen, normalized ResNet feature maps for the exact same training frames."""
    def __init__(self,features):
        super().__init__()
        self.features=features

    def select(self,indices):
        self.current=self.features[indices].unbind(1)
        self.view=0

    def forward(self,rgb):
        fmap=self.current[self.view].contiguous(memory_format=torch.channels_last)
        self.view+=1
        assert len(rgb)==len(fmap)
        return {"feature_map":fmap}


@torch.no_grad()
def cache(policy,images,x):
    # No stochastic augmentation. Frozen BatchNorm statistics are identical on every pass.
    policy.eval()
    backbone=policy.model.backbone
    assert not any(p.requires_grad for p in backbone.parameters())
    blocks=[]
    for ids in torch.arange(len(x),device=x.device).split(96):
        norm=policy.normalize_inputs(act.observation(images[ids],x[ids]))
        blocks.append(torch.stack([backbone(norm[k])["feature_map"] for k in policy.config.image_features],1))
    cached=CachedBackbone(torch.cat(blocks))
    ids=torch.tensor([85,700,8639,8640,len(x)-1],device=x.device)
    obs=act.observation(images[ids],x[ids])
    expected=policy.predict_action_chunk(obs)
    policy.model.backbone=cached
    cached.select(ids)
    got=policy.predict_action_chunk(obs)
    largest=(got-expected).abs().max().item()
    print("CACHE_CHECK maximum action difference",largest,flush=True)
    assert largest<.01 and cached.view==3
    return backbone


def train(epochs,fast):
    torch.manual_seed(act.SEED)
    images,x,y,ends,records=data()
    # Old weights are never loaded. Statistics include train frames only, with no padding.
    policy=act.build(x[None],y[None])
    opt=torch.optim.AdamW(policy.get_optim_params(),lr=policy.config.optimizer_lr,
                          weight_decay=policy.config.optimizer_weight_decay,fused=act.DEVICE=="cuda")
    n,bs=len(x),96
    steps=epochs*math.ceil(n/bs)
    def factor(i):
        if i<100: return (i+1)/100
        return .03+.97*.5*(1+math.cos(math.pi*(i-100)/max(1,steps-100)))
    scheduler=torch.optim.lr_scheduler.LambdaLR(opt,factor)
    offsets=torch.arange(act.CHUNK,device=x.device)
    config=dict(framework="lerobot",version=version("lerobot"),policy=type(policy).__module__+".ACTPolicy",
                device=act.DEVICE,torch=str(torch.__version__),seed=act.SEED,train_ids=TRAIN,
                frames=n,episode_lengths=[m["steps"] for m in records],held_out=VAL+[25],
                trainable=sum(p.numel() for p in policy.parameters() if p.requires_grad),
                parameters=sum(p.numel() for p in policy.parameters()),batch=bs,epochs=epochs,
                chunk_size=act.CHUNK,step_hz=20,steps=steps,backbone="ResNet18 ImageNet1K V1 frozen",
                feature_cache=fast,initialization="fresh ACT",instruction=records[0]["instruction"])
    print("CONFIG",config,flush=True)
    torch.backends.cudnn.allow_tf32=False
    torch.set_float32_matmul_precision("highest")
    frozen=cache(policy,images,x) if fast else policy.model.backbone
    torch.set_float32_matmul_precision("high")
    history=[]
    start=time.monotonic()
    for epoch in range(epochs):
        policy.train()
        policy.model.backbone.eval()
        accum=np.zeros(3)
        for ix in torch.randperm(n,device=x.device).split(bs):
            target=ix[:,None]+offsets
            limit=ends[ix,None]
            batch=act.observation(images[ix],x[ix])
            batch[act.ACTION]=y[torch.minimum(target,limit-1)]
            batch["action_is_pad"]=target>=limit
            if fast: policy.model.backbone.select(ix)
            opt.zero_grad(set_to_none=True)
            loss,info=policy(batch)
            if fast: assert policy.model.backbone.view==3
            loss.backward()
            torch.nn.utils.clip_grad_norm_(policy.parameters(),1.,error_if_nonfinite=True)
            opt.step()
            scheduler.step()
            accum+=np.array([loss.item(),info["l1_loss"],info["kld_loss"]])*len(ix)
        row=dict(epoch=epoch+1,loss=accum[0]/n,l1=accum[1]/n,kl=accum[2]/n,
                 seconds=round(time.monotonic()-start,2))
        history.append(row)
        print("EPOCH",row,flush=True)
        act.write(RUN/"training.json",dict(config=config,log=history))
    policy.model.backbone=frozen
    torch.set_float32_matmul_precision("highest")
    policy.eval()
    policy.config.pretrained_backbone_weights=None
    policy.save_pretrained(RUN/"pretrained_model")
    ids=[0,130,8671,n-1]
    batch=act.observation(images[ids],x[ids])
    loaded=act.load(RUN)
    with torch.no_grad():
        assert torch.allclose(loaded.predict_action_chunk(batch),policy.predict_action_chunk(batch),atol=.005,rtol=.001)
    print("SAVED",hashlib.sha256((RUN/"pretrained_model/model.safetensors").read_bytes()).hexdigest(),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["train","evaluate","serve","check","report"])
    parser.add_argument("--epochs",type=int,default=60)
    parser.add_argument("--no-cache",action="store_true")
    args=parser.parse_args()
    torch.set_float32_matmul_precision("high" if args.mode=="train" else "highest")
    for path in [ROOT,ROOT.parent,ROOT.parent/".env",act.DATA,ROOT/"data"]:
        assert os.statvfs(path).f_flag & os.ST_RDONLY,path
    if args.mode=="train": train(args.epochs,not args.no_cache)
    if args.mode=="serve": act.serve(RUN)
    if args.mode=="evaluate": act.evaluate(RUN)
    if args.mode=="check":
        import lerobot
        print("READ_ONLY_OK",sys.prefix,lerobot.__file__,act.DEVICE)
        assert Path(lerobot.__file__).resolve().is_relative_to(ROOT.parent/".env")
        for i in TRAIN+VAL:
            if folder(i).joinpath("episode.json").exists(): print("CHECKED",i,check(i)[0]["steps"])
    if args.mode=="report":
        from review import report
        report()
