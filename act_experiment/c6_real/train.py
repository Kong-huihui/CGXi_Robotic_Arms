"""Train LeRobot ACT on all within-episode action windows. No depth or simulator input."""
import csv
import hashlib
import json
import math
import os
import time
from pathlib import Path
import torch
from importlib.metadata import version
from policy import (ACTPolicy, BASE_LR, BATCH, CHUNK, EPOCHS, SAVES, SEED, VISION_LR,
                    Data, build, setup, update)
from rgb_data import CAMS, HEIGHT, META, OUT, ROOT, TRAIN, VAL, WIDTH, write


@torch.no_grad()
def validate(p,ds,std,mask=None):
    p.eval()
    hist=torch.zeros(CHUNK,8,device="cuda",dtype=torch.float64)
    for ix in torch.arange(ds.n,device="cuda").split(BATCH):
        b,y,pad=ds.read(ix,ablate=mask)
        pred=p.predict_action_chunk(b)
        keep=(~pad).unsqueeze(-1)
        hist[:,:7]+=((pred-y).abs()*keep).sum(0)
        hist[:,7:]+=keep.sum(0)
    errors=hist[:,:7].sum(0)/hist[:,7].sum()
    first=hist[0,:7]/hist[0,7]
    last=hist[-1,:7]/hist[-1,7]
    return dict(val_l1=float((errors/std).mean()),joint_deg=float(errors[:6].mean()),
                gap_mm=float(errors[6]),first_joint_deg=float(first[:6].mean()),
                first_gap_mm=float(first[6]),last_joint_deg=float(last[:6].mean()),last_gap_mm=float(last[6]))


def metrics(rows):
    tmp=OUT/"metrics.tmp"
    with tmp.open("w") as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    tmp.replace(OUT/"metrics.csv")
    if len(rows)%10 and len(rows)!=1:return
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    fig=Figure(figsize=(10,6),tight_layout=True)
    FigureCanvasAgg(fig)
    ax,lr=fig.subplots(2,gridspec_kw={"height_ratios":[2,1]})
    epochs=[r["epoch"] for r in rows]
    for name,col,label in [("train_l1","#026f83","Training L1"),("val_l1","#c35814","Validation L1"),
                           ("loss","#74829a","Training L1 + KL")]:
        ax.plot(epochs,[r[name] for r in rows],label=label,color=col)
    ax.set_yscale("log")
    ax.set_title("C6   /   ACT     ·     27 train, 3 validation     ·     dual RGB")
    ax.set_ylabel("Normalized error")
    for name,col in [("policy_lr","#026f83"),("backbone_lr","#c35814")]:
        lr.plot(epochs,[r[name] for r in rows],label=name,color=col)
    lr.set_xlabel("Epoch")
    lr.set_ylabel("Learning rate")
    for a in (ax,lr):
        a.grid(alpha=.22)
        a.legend(loc="best")
        for k in SAVES:
            if k<=epochs[-1]:a.axvline(k,color="#96a1ac",lw=.7,ls=":")
    fig.savefig(tmp,format="png",dpi=120)
    tmp.replace(OUT/"loss.png")
    fig.clear()


def train():
    setup()
    assert not (OUT/"done.json").exists()
    verified=json.loads((OUT/"verified_data.json").read_text())
    assert verified["sha256"]==hashlib.sha256((ROOT/"SHA256SUMS").read_bytes()).hexdigest()
    assert verified["rows"]==24858 and set(TRAIN).isdisjoint(VAL)
    x,v=Data(TRAIN),Data(VAL)
    p,opt=build(x)
    std=x.y.std(0)
    batches=math.ceil(x.n/BATCH)
    warmup=3*batches
    def factor(i):
        if i<warmup:return (i+1)/warmup
        a=min(1.,(i-warmup)/(EPOCHS*batches-warmup))
        return .01+.99*.5*(1+math.cos(math.pi*a))
    sched=torch.optim.lr_scheduler.LambdaLR(opt,factor)
    cfg=dict(train=TRAIN,validation=VAL,train_rows=x.n,validation_rows=v.n,seed=SEED,epochs=EPOCHS,
             save_epochs=SAVES,steps_per_epoch=batches,batch=BATCH,warmup=warmup,policy_lr=BASE_LR,
             backbone_lr=VISION_LR,height=HEIGHT,width=WIDTH,chunk_size=CHUNK,features=META["features"],
             inputs=CAMS,control_hz=20,normalization="train only, RGB ImageNet",
             gpu=torch.cuda.get_device_name(),framework="LeRobot ACT",lerobot=version("lerobot"),
             manifest=verified["sha256"],torch=str(torch.__version__))
    write(OUT/"settings.json",cfg)
    print("CONFIG",cfg,flush=True)
    history=[]
    latest=OUT/"latest.pt"
    best=math.inf
    if latest.exists():
        ck=torch.load(latest,map_location="cpu",weights_only=True)
        assert ck["config"]==cfg
        p.load_state_dict(ck["policy"],strict=True)
        opt.load_state_dict(ck["optimizer"])
        sched.load_state_dict(ck["scheduler"])
        history=ck["history"]
        best=min(r["val_l1"] for r in history)
        torch.set_rng_state(ck["cpu_rng"])
        torch.cuda.set_rng_state(ck["gpu_rng"])
        assert len(history)*batches==sched.last_epoch
        print("RESUME",len(history))
        del ck
    for epoch in range(len(history)+1,EPOCHS+1):
        start=time.monotonic()
        p.train()
        losses=torch.zeros(4,device="cuda",dtype=torch.float64)
        for step,ix in enumerate(torch.randperm(x.n,device="cuda").split(BATCH)):
            loss,l1,kl,norm=update(p,opt,x,ix,epoch==1 and step==0)
            sched.step()
            losses+=torch.stack([loss,loss.new_tensor(l1),loss.new_tensor(kl),norm])*len(ix)
            if epoch==1 and step in (0,9,49):
                print("STEP",step+1,"loss",float(loss),"elapsed_s",round(time.monotonic()-start,2))
        total,l1,kl,gn=(losses/x.n).tolist()
        val=validate(p,v,std)
        lr,vision_lr=sched.get_last_lr()
        row=dict(epoch=epoch,steps=sched.last_epoch,loss=total,train_l1=l1,kl=kl,grad_norm=gn,
                 policy_lr=lr,backbone_lr=vision_lr,**val,seconds=round(time.monotonic()-start,3))
        if not all(math.isfinite(f) for f in row.values()):raise FloatingPointError(row)
        history.append(row)
        if row["val_l1"]<best:
            best=row["val_l1"]
            # Publish the self-contained LeRobot model, never a partially written weight file.
            tmp=OUT/"new_best"
            tmp.mkdir(exist_ok=True)
            p.save_pretrained(tmp)
            dest=OUT/"pretrained_model"
            dest.mkdir(exist_ok=True)
            for f in ("config.json","model.safetensors"):(tmp/f).replace(dest/f)
            write(OUT/"best.json",row)
        if epoch%10==0 or epoch==1:
            tmp=OUT/"latest.tmp"
            torch.save(dict(config=cfg,policy=p.state_dict(),optimizer=opt.state_dict(),
                       scheduler=sched.state_dict(),history=history,cpu_rng=torch.get_rng_state(),
                       gpu_rng=torch.cuda.get_rng_state()),tmp)
            if epoch in SAVES:
                os.link(tmp,OUT/f"checkpoint-{epoch:03d}.pt")
            tmp.replace(latest)
        metrics(history)
        print("EPOCH",json.dumps(row),flush=True)
    assert sorted(int(f.stem.split("-")[1]) for f in OUT.glob("checkpoint-*.pt"))==SAVES
    for epoch in SAVES:
        ck=torch.load(OUT/f"checkpoint-{epoch:03d}.pt",map_location="cpu",weights_only=True,mmap=True)
        assert ck["history"][-1]["epoch"]==epoch and ck["optimizer"]["state"] and ck["scheduler"]["last_epoch"]==epoch*batches
        del ck
    model=ACTPolicy.from_pretrained(OUT/"pretrained_model",strict=True,local_files_only=True)
    scores={key or "both":validate(model,v,std,key) for key in [None,*CAMS]}
    bestrow=json.loads((OUT/"best.json").read_text())
    if abs(scores["both"]["val_l1"]-bestrow["val_l1"])>.002:
        raise RuntimeError("exported validation did not reproduce")
    write(OUT/"done.json",dict(epochs=EPOCHS,checkpoints=SAVES,steps=EPOCHS*batches,
          best_epoch=bestrow["epoch"],metrics_by_masked_camera=scores,
          model_sha256=hashlib.sha256((OUT/"pretrained_model/model.safetensors").read_bytes()).hexdigest()))
    print("ACT COMPLETE",scores,flush=True)


if __name__=="__main__":
    train()
