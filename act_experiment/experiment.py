"""Project-local adapter for Hugging Face LeRobot ACT. No changes to LeRobot or the simulator."""
import argparse
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import sys
import time

import cv2
import numpy as np
import torch
from lerobot.configs.types import FeatureType, PolicyFeature
from lerobot.policies.act.configuration_act import ACTConfig
from lerobot.policies.act.modeling_act import ACTPolicy

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parent / "vla/data"
OUT = ROOT / "output"
KEYS = ["observation.images." + key for key in ("overhead", "left_wrist", "right_wrist")]
STATE = "observation.state"
ACTION = "action"
ARM = [i for i in range(14) if i%7 != 6]
GAP = [6,13]
H, W, CHUNK = 64, 96, 40
SEED = 20261212
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)+"\n")


def resize(rgb):
    result = np.empty((*rgb.shape[:-3],H,W,3),dtype=np.uint8)
    for src, dst in zip(rgb.reshape(-1,160,256,3),result.reshape(-1,H,W,3)):
        cv2.resize(src,(W,H),dst=dst,interpolation=cv2.INTER_AREA)
    return result


def load_data(split):
    ids = list(range(16)) if split=="train" else list(range(16,20))
    images, states, labels = [], [], []
    for i in ids:
        p = DATA / f"episode_{i:02d}"
        meta = json.loads((p/"episode.json").read_text())
        assert meta["episode"]==i and meta["split"]==split and meta["success"]
        assert meta["fps"]==20 and meta["cameras"]==["Overhead","Left wrist","Right wrist"]
        rgb = np.load(p/"rgb.npy",mmap_mode="r")
        assert rgb.shape==(540,3,160,256,3)
        images.append(torch.from_numpy(resize(rgb)).to(DEVICE))
        with np.load(p/"signals.npz") as z:
            states.append(z["state"])
            labels.append(z["action"])
    x = torch.from_numpy(np.stack(states)).to(DEVICE)
    y = torch.from_numpy(np.stack(labels)).to(DEVICE)
    assert x.shape==y.shape==(len(ids),540,14)
    assert torch.isfinite(x).all() and torch.isfinite(y).all()
    return torch.cat(images),x,y


def observation(images,state):
    # uint8 NHWC -> float NCHW. LeRobot handles channel and state normalization.
    return {STATE:state, **{key:images[:,i].permute(0,3,1,2).float()/255.
                            for i,key in enumerate(KEYS)}}


def build(x,y):
    cfg = ACTConfig(
        input_features={STATE:PolicyFeature(FeatureType.STATE,(x.shape[-1],)),
                        **{k:PolicyFeature(FeatureType.VISUAL,(3,H,W)) for k in KEYS}},
        output_features={ACTION:PolicyFeature(FeatureType.ACTION,(14,))},
        chunk_size=CHUNK,n_action_steps=1,temporal_ensemble_coeff=.01,
        vision_backbone="resnet18", pretrained_backbone_weights="ResNet18_Weights.IMAGENET1K_V1",
        dim_model=192, dim_feedforward=768,n_heads=6,n_encoder_layers=3,n_decoder_layers=1,
        use_vae=True,n_vae_encoder_layers=2,latent_dim=16,kl_weight=10.,dropout=.01,
        optimizer_lr=2.e-4,device=DEVICE,push_to_hub=False)
    stats={k:{"mean":torch.tensor([.485,.456,.406]).view(3,1,1),
              "std":torch.tensor([.229,.224,.225]).view(3,1,1)} for k in KEYS}
    for k,v in [(STATE,x),(ACTION,y)]:
        stats[k]={"mean":v.mean((0,1)).cpu(),"std":v.std((0,1)).clamp_min(.01).cpu()}
    policy=ACTPolicy(cfg,dataset_stats=stats).to(DEVICE)
    policy.model.backbone.requires_grad_(False).to(memory_format=torch.channels_last)
    return policy


def train(run, epochs):
    torch.manual_seed(SEED)
    images,x,y=load_data("train")
    policy=build(x,y)
    opt=torch.optim.AdamW(policy.get_optim_params(),lr=policy.config.optimizer_lr,
                          weight_decay=policy.config.optimizer_weight_decay,fused=DEVICE=="cuda")
    n,bs=len(images),96
    total_steps=epochs*math.ceil(n/bs)
    def lr_factor(i):
        if i<100:
            return (i+1)/100
        return .03+.97*.5*(1+math.cos(math.pi*(i-100)/max(1,total_steps-100)))
    sched=torch.optim.lr_scheduler.LambdaLR(opt, lr_factor)
    time_index=torch.arange(CHUNK,device=DEVICE)
    config=dict(framework="lerobot",version=version("lerobot"),policy=type(policy).__module__+".ACTPolicy",
                device=DEVICE,torch=str(torch.__version__),seed=SEED,train_ids=list(range(16)),
                trainable=sum(p.numel() for p in policy.parameters() if p.requires_grad),
                parameters=sum(p.numel() for p in policy.parameters()),batch=bs,epochs=epochs,
                chunk_size=CHUNK,step_hz=20,steps=total_steps,backbone="ResNet18 ImageNet1K V1 frozen")
    print("CONFIG",config,flush=True)
    log=[]
    start=time.monotonic()
    for e in range(epochs):
        policy.train()
        policy.model.backbone.eval()
        accum=np.zeros(3)
        for ix in torch.randperm(n,device=DEVICE).split(bs):
            ep,t = ix//540,ix%540
            idx = t[:,None]+time_index
            batch = observation(images[ix],x[ep,t])
            batch[ACTION] = y[ep[:,None],idx.clamp_max(539)]
            batch["action_is_pad"] = idx>=540
            opt.zero_grad(set_to_none=True)
            loss,info=policy(batch)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(policy.parameters(),1.,error_if_nonfinite=True)
            opt.step()
            sched.step()
            accum+=np.array([loss.item(),info["l1_loss"],info["kld_loss"]])*len(ix)
        row=dict(epoch=e+1,loss=accum[0]/n,l1=accum[1]/n,kl=accum[2]/n,
                 seconds=round(time.monotonic()-start,2))
        log.append(row)
        print("EPOCH",row,flush=True)
        write(run/"training.json",dict(config=config,log=log))
    policy.eval()
    # Store all vision weights in the checkpoint. Reloading never fetches weights.
    policy.config.pretrained_backbone_weights=None
    policy.save_pretrained(run/"pretrained_model")
    print("SAVED",run/"pretrained_model",flush=True)


def load(run):
    return ACTPolicy.from_pretrained(str(run/"pretrained_model"),local_files_only=True,strict=True).eval()


def errors(pred, truth):
    delta=(pred-truth).abs()
    return dict(joint_mae_deg=float(delta[...,ARM].mean()),gap_mae_mm=float(delta[...,GAP].mean()))


@torch.inference_mode()
def evaluate(run):
    policy=load(run)
    rgb,x,y=load_data("val")
    outputs=[]
    for ids in torch.arange(len(rgb),device=DEVICE).split(96):
        outputs.append(policy.predict_action_chunk(observation(rgb[ids],x.flatten(0,1)[ids])))
    p=torch.cat(outputs).view(len(x),540,CHUNK,14)
    assert torch.isfinite(p).all()
    results={"validation_ids":[16,17,18,19],"horizons":{}}
    for h in (1,10,20,40):
        gt=y[:,h-1:]
        results["horizons"][h]=dict(act=errors(p[:,:541-h,h-1],gt),hold=errors(x[:,:541-h],gt))
    averaged=[]
    for j in range(len(x)):
        policy.reset()
        averaged.append(torch.cat([policy.temporal_ensembler.update(p[j:j+1,t]) for t in range(540)]))
    ensemble=torch.stack(averaged)
    policy.reset()
    first=policy.select_action(observation(rgb[:1],x[0,:1]))
    print("BATCH_CHECK",first,p[0,0,0],(first-p[0,0,0]).abs().max())
    assert torch.allclose(first,p[0,0,0],atol=.005,rtol=.001)
    results["temporal_ensemble"]=errors(ensemble,y)
    np.savez_compressed(run/"validation.npz",ids=results["validation_ids"],
                        prediction=p.cpu().numpy(),ensemble=ensemble.cpu().numpy())
    write(run/"metrics.json",results)
    print(json.dumps(results,indent=2))


@torch.inference_mode()
def serve(run):
    # Raw frames and actual measured joints arrive on a private subprocess pipe.
    # No simulator pose, task ID, expert commands, or validation labels are passed in.
    import contextlib
    pipe=sys.stdout.buffer
    with contextlib.redirect_stdout(sys.stderr):
        policy=load(run)
        policy.reset()
        pipe.write(b"READY\n")
        pipe.flush()
        source=sys.stdin.buffer
        while True:
            op=source.read(1)
            if op==b"R":
                policy.reset()
                continue
            if not op or op==b"Q":
                return
            assert op==b"O"
            state=np.frombuffer(source.read(14*4),dtype="<f4").copy()
            image=np.frombuffer(source.read(3*160*256*3),dtype="u1").reshape(3,160,256,3)
            batch=observation(torch.from_numpy(resize(image)).to(DEVICE)[None],
                              torch.from_numpy(state).to(DEVICE)[None])
            action=policy.select_action(batch)
            pipe.write(action.cpu().numpy().astype("<f4").tobytes())
            pipe.flush()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=("train","evaluate","serve","check"))
    parser.add_argument("--epochs",type=int,default=45)
    args=parser.parse_args()
    torch.set_float32_matmul_precision("high" if args.command=="train" else "highest")
    run=OUT/"act"
    run.mkdir(exist_ok=True)
    if args.command=="check":
        import lerobot
        print("ENV",sys.prefix,lerobot.__file__,version("lerobot"),DEVICE)
        assert Path(lerobot.__file__).resolve().is_relative_to(ROOT/".env")
        for p in (ROOT.parent,ROOT,DATA,ROOT/".env"):
            assert os.statvfs(p).f_flag & os.ST_RDONLY, p
        print("READ_ONLY_OK")
    if args.command=="train":
        train(run,args.epochs)
    if args.command=="evaluate":
        evaluate(run)
    if args.command=="serve":
        serve(run)


if __name__=="__main__":
    main()
