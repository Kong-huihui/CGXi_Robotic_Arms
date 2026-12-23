"""Train on 16 demonstrations, then score on all four unseen-start episodes."""
import argparse
import json
import time

import numpy as np
import torch
from torch.nn import functional as F

from .dataset import RUN, episode, metadata, stack
from .policy import ARM, JAW, CHANNELS, HORIZON, TinyVLA, load_policy
from .tasks import tasks


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n")


def loss_fn(pred, label, mask):
    # Equal weight per group, rather than allowing 12 arm joints to hide jaw errors.
    err = F.smooth_l1_loss(pred, label, beta=.15, reduction="none")
    err = .65*err[:,:,ARM].mean(-1) + .35*err[:,:,JAW].mean(-1)
    return (err*mask[...,0]).sum()/mask.sum()


def fit(run, ids, epochs, seed, device, batch=128):
    torch.manual_seed(seed)
    run.mkdir(parents=True, exist_ok=True)
    vocab = "".join(sorted(set("".join(metadata(i)["instruction"] for i in ids))))
    print("Reading training episodes",ids,flush=True)
    images, counts, states, target, mask = stack(ids,vocab,device)
    model = TinyVLA(vocab).to(device)
    model.camera.to(memory_format=torch.channels_last)
    model.fit_normalization(states,target,mask)
    labels = target/model.scale
    opt = torch.optim.AdamW(model.parameters(), lr=.0015,weight_decay=.001)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt,epochs,eta_min=.00004)
    config = dict(epochs=epochs, train_ids=ids, parameters=sum(p.numel() for p in model.parameters()),
                  batch=batch, seed=seed, horizon=HORIZON, channels=CHANNELS, device=str(device),
                  updates_per_epoch=(len(images)+batch-1)//batch, torch=str(torch.__version__))
    print("TRAIN",config,flush=True)
    start = time.monotonic()
    log = []
    for e in range(epochs):
        model.train()
        total = torch.zeros((),device=device)
        for ix in torch.randperm(len(images), device=device).split(batch):
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device_type=device.type, dtype=torch.bfloat16,enabled=device.type=="cuda"):
                out = model(images[ix],counts[ix],states[ix])
            loss = loss_fn(out.float(), labels[ix], mask[ix])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.)
            opt.step()
            total += loss.detach()*len(ix)
        row = dict(epoch=e+1, loss=float(total/len(images)), lr=opt.param_groups[0]['lr'],
                   seconds=round(time.monotonic()-start,2))
        assert np.isfinite(row["loss"])
        sched.step()
        log.append(row)
        if e==0 or (e+1)%5==0 or e+1==epochs:
            print("EPOCH",row,flush=True)
            save_json(run/"training.json",dict(config=config,log=log))
    torch.save({"vocab":vocab,"weights":model.state_dict(),"config":config},run/"model.pt")
    return log


def scores(y, target, mask):
    result = {}
    for h in [1,10,20]:
        valid = mask[:,h-1,0]
        diff = (y[valid,h-1]-target[valid,h-1]).abs()
        moving = target[valid,h-1].abs()
        row = dict(n=len(diff))
        for k,idx,threshold in (("deg",ARM,1.),("mm",JAW,2.)):
            err = diff[:,idx]
            active = moving[:,idx] > threshold
            row["mae_"+k] = float(err.mean())
            row["moving_mae_"+k] = float(err[active].mean())
            row["moving_count_"+k] = int(active.sum())
        result[str(h)] = row
    return result


@torch.no_grad()
def evaluate(run, ids, device):
    model = load_policy(run/"model.pt",device)
    frames, words, states, target, mask = stack(ids,model.vocab,device)
    def predict(mode):
        pred = []
        for ix in torch.arange(len(frames), device=device).split(128):
            # Perturb just one input, retaining state, labels and timestamps.
            shift = (ix//540)*540+(ix+180)%540
            rgb = frames[shift] if mode=="shift_rgb" else frames[ix]
            txt = words[ix]
            pred.append(model(rgb,txt,states[ix])*model.scale)
        return torch.cat(pred)
    full = predict("full")
    results = {"val_ids":ids,"full":scores(full,target,mask),
               "hold":scores(torch.zeros_like(target),target,mask)}
    results["shift_rgb"] = scores(predict("shift_rgb"),target,mask)
    results["per_episode"] = {i:scores(*[x[j*540:(j+1)*540] for x in (full,target,mask)])
                              for j,i in enumerate(ids)}
    save_json(run/"metrics.json",results)
    np.savez_compressed(run/"predictions.npz",ids=ids,action=(full+states[:,None,:14]).cpu().numpy()
                        .reshape(len(ids),540,HORIZON,14), valid=mask.cpu().numpy().reshape(len(ids),540,HORIZON))
    for mode in ("full","hold","shift_rgb"):
        print(mode,[(h,round(m["mae_deg"],4),round(m["mae_mm"],4)) for h,m in results[mode].items()])


def infer(run, i, step, instruction, device):
    model = load_policy(run/"model.pt",device)
    folder = episode(i)
    rgb = np.load(folder/"rgb.npy", mmap_mode="r")[step]
    with np.load(folder/"signals.npz") as data:
        state = data["state"][max(0,step-20):step+1]
    instruction = instruction or metadata(i)["instruction"]
    if instruction not in {task.instruction for task in tasks()}:
        raise ValueError("Use the recorded task instruction")
    targets = model.predict(rgb,instruction,state)
    print(instruction, "episode",i, "frame",step, "predicted future targets")
    print(CHANNELS)
    print(targets.round(3))


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("action", choices=["train","fit","eval","infer","report"])
    ap.add_argument("--epochs",type=int,default=50)
    ap.add_argument("--seed",type=int,default=20261212)
    ap.add_argument("--episode",type=int,default=16,choices=range(20))
    ap.add_argument("--step",type=int,default=300)
    ap.add_argument("--instruction")
    args=ap.parse_args()
    assert 0<=args.step<540 and args.epochs>0
    torch.set_float32_matmul_precision("high")
    device=torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if args.action in ("train","fit"):
        fit(RUN,[t.episode for t in tasks() if t.split=="train"],args.epochs,args.seed,device)
    if args.action in ("eval","train"):
        evaluate(RUN,[t.episode for t in tasks() if t.split=="val"],device)
    elif args.action=="report":
        from .report import export
        export()
    elif args.action=="infer":
        infer(RUN,args.episode,args.step,args.instruction,device)


if __name__=="__main__":
    main()
