"""Two-view end-to-end ACT for the right C6. No robot or network interface."""
import hashlib
import math
import os
import time
from pathlib import Path
import numpy as np
import torch
from lerobot.configs.types import FeatureType, PolicyFeature
from lerobot.policies.act.configuration_act import ACTConfig
from lerobot.policies.act.modeling_act import ACTPolicy
from rgb_data import aligned, CACHE, CAMS, HEIGHT, WIDTH, META, OUT, TRAIN, write

KEYS=["observation.images."+v for v in CAMS]
STATE,ACTION="observation.state","action"
SEED=20261218
BATCH=192
CHUNK=40
EPOCHS=3000
SAVES=list(range(200,EPOCHS+1,200))
BASE_LR=1.5e-4
VISION_LR=1.5e-5


def setup():
    assert torch.cuda.device_count()==1 and "H100" in torch.cuda.get_device_name()
    torch.manual_seed(SEED)
    torch.set_float32_matmul_precision("high")
    torch.set_num_threads(3)


class Data:
    def __init__(self,ids):
        self.ids=list(ids)
        self.counts=[META["episodes"][i-1]["rows"] for i in ids]
        self.n=sum(self.counts)
        self.images=torch.empty((self.n,2,HEIGHT,WIDTH,3),device="cuda",dtype=torch.uint8)
        self.x=torch.empty(self.n,7,device="cuda")
        self.y=torch.empty_like(self.x)
        self.end=torch.empty(self.n,device="cuda",dtype=torch.long)
        self.steps=torch.arange(CHUNK,device="cuda")
        self.phase=[]
        j=0
        for i,n in zip(ids,self.counts,strict=True):
            rgb=np.load(CACHE/f"{i:02}.npy",allow_pickle=False)
            d=aligned(i)
            sl=slice(j,j+n)
            self.images[sl].copy_(torch.from_numpy(rgb))
            self.x[sl].copy_(torch.from_numpy(d["state"]))
            self.y[sl].copy_(torch.from_numpy(d["action"]))
            self.end[sl]=j+n
            self.phase.extend(d["phase"].tolist())
            j+=n
        self.phase=np.asarray(self.phase)
        assert self.x.std(0).min()>.01 and self.y.std(0).min()>.01

    def read(self,idx,train=False,ablate=None):
        rgb=self.images[idx].float().div_(255.)
        if train:
            gain=torch.empty(len(idx),2,1,1,1,device="cuda").uniform_(.96,1.04)
            rgb.mul_(gain).clamp_(0,1)
        batch={STATE:self.x[idx]}
        for j,k in enumerate(KEYS):
            img=rgb[:,j].permute(0,3,1,2)
            if ablate==CAMS[j]:img=torch.full_like(img,.5)
            batch[k]=img
        f=idx[:,None]+self.steps
        stop=self.end[idx,None]
        y=self.y[torch.minimum(f,stop-1)]
        pad=f>=stop
        if train:batch.update(action=y, action_is_pad=pad)
        return batch,y,pad


def build(train):
    weights=Path(os.environ["TORCH_HOME"])/"hub/checkpoints/resnet18-f37072fd.pth"
    assert hashlib.sha256(weights.read_bytes()).hexdigest()=="f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec"
    cfg=ACTConfig(input_features={STATE:PolicyFeature(FeatureType.STATE,(7,)),
             **{k:PolicyFeature(FeatureType.VISUAL,(3,HEIGHT,WIDTH)) for k in KEYS}},
        output_features={ACTION:PolicyFeature(FeatureType.ACTION,(7,))},
        chunk_size=CHUNK,n_action_steps=1,temporal_ensemble_coeff=.01,
        vision_backbone="resnet18",pretrained_backbone_weights="ResNet18_Weights.IMAGENET1K_V1",
        dim_model=256,dim_feedforward=1024,n_heads=8,n_encoder_layers=4,n_decoder_layers=1,
        use_vae=True,n_vae_encoder_layers=2,latent_dim=16,kl_weight=1.,dropout=.05,
        optimizer_lr=BASE_LR,optimizer_lr_backbone=VISION_LR,device="cuda",push_to_hub=False)
    stats={k:{"mean":torch.tensor([.485,.456,.406]).view(3,1,1),
              "std":torch.tensor([.229,.224,.225]).view(3,1,1)} for k in KEYS}
    for k,x in [(STATE,train.x),(ACTION,train.y)]:
        stats[k]={"mean":x.mean(0).cpu(),"std":x.std(0).cpu()}
    policy=ACTPolicy(cfg,dataset_stats=stats).cuda()
    # A saved model includes all weights, so reloading needs no network or initializer.
    policy.config.pretrained_backbone_weights=None
    policy.model.backbone.requires_grad_(True).to(memory_format=torch.channels_last)
    policy.model.encoder_img_feat_input_proj.requires_grad_(True)
    assert list(policy.config.image_features)==KEYS
    groups=policy.get_optim_params()
    assert all(p.requires_grad for p in policy.model.parameters())
    assert {id(p) for p in policy.model.parameters()}=={id(p) for g in groups for p in g["params"]}
    opt=torch.optim.AdamW(groups,lr=BASE_LR,weight_decay=1e-4,fused=True)
    # Keep the VAE, normalization and action head in FP32.
    backbone=policy.model.backbone
    original=backbone.forward
    def vision(rgb):
        if not backbone.training:
            return original(rgb)
        with torch.autocast("cuda",dtype=torch.bfloat16):
            feats=original(rgb)["feature_map"]
        return {"feature_map":feats.float()}
    backbone.forward=vision
    return policy,opt


def parts(policy):
    return {"backbone":policy.model.backbone,"projection":policy.model.encoder_img_feat_input_proj,
            "action_head":policy.model.action_head}


def snapshot(p):
    return {k:[x.detach().clone() for x in m.parameters()] for k,m in parts(p).items()}


def evidence(p,before):
    report={}
    for k,m in parts(p).items():
        pairs=list(zip(m.parameters(),before[k],strict=True))
        assert all(x.grad is not None for x,_ in pairs)
        grad=sum(x.grad.square().sum() for x,_ in pairs).sqrt().item()
        delta=sum((x.detach()-a).square().sum() for x,a in pairs).sqrt().item()
        assert 0<grad<math.inf and 0<delta<math.inf,k
        report[k]=dict(grad_l2=grad,delta_l2=delta,parameters=sum(x.numel() for x,_ in pairs))
    return report


def update(p,opt,data,idx,probe=False):
    b,_,_=data.read(idx,train=True)
    before=snapshot(p) if probe else None
    if probe:
        # LeRobot runs input normalization under no_grad. Probe the tensors
        # that actually enter the shared backbone in camera order.
        inputs=[]
        def capture(module,args):
            inputs.append(args[0].requires_grad_())
        hook=p.model.backbone.register_forward_pre_hook(capture)
    opt.zero_grad(set_to_none=True)
    loss,info=p(b)
    if probe:hook.remove()
    loss.backward()
    norm=torch.nn.utils.clip_grad_norm_(p.parameters(),1.,error_if_nonfinite=True)
    opt.step()
    if probe:
        report=evidence(p,before)
        report["image_grad_l2"]={k:v.grad.norm().item() for k,v in zip(KEYS,inputs,strict=True)}
        assert all(0<g<math.inf for g in report["image_grad_l2"].values())
        print("TRAINABLE",report,flush=True)
        write(OUT/("probe.json" if data.n<10000 else "trainable.json"),report)
    return loss.detach(),info["l1_loss"],info["kld_loss"],norm.detach()


if __name__=="__main__":
    setup()
    data=Data([1,3])
    policy,opt=build(data)
    policy.train()
    for k in range(66):
        if k==6:
            torch.cuda.synchronize()
            start=time.monotonic()
        vals=update(policy,opt,data,torch.randint(data.n,(BATCH,),device="cuda"),k==0)
    torch.cuda.synchronize()
    sec=(time.monotonic()-start)/60
    steps=math.ceil(sum(META["episodes"][i-1]["rows"] for i in TRAIN)/BATCH)
    print("BENCH",dict(batch=BATCH,sec_per_step=sec,steps_per_epoch=steps,epoch_s=steps*sec,
                  peak_gib=torch.cuda.max_memory_allocated()/2**30,loss=vals[0].item()))
    policy.save_pretrained(OUT/"smoke")
    reload=ACTPolicy.from_pretrained(OUT/"smoke",strict=True,local_files_only=True)
    b,_,_=data.read(torch.arange(4,device="cuda"))
    y=reload.predict_action_chunk(b)
    assert y.shape==(4,40,7) and torch.isfinite(y).all()
    print("RELOAD OK",y.shape)
