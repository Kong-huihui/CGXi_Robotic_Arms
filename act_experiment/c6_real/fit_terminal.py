"""H100 feature extraction and done training, using only the existing RGB cache."""
import json
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import save_file
from lerobot.policies.act.modeling_act import ACTPolicy

from rgb_data import aligned, CACHE, CAMS, OUT, TRAIN, VAL, verify, write
from terminal import CAP, MODEL_HASH, EndHead, check_weights, predict

HERE = Path(__file__).resolve().parent


@torch.no_grad()
def extract(p, episode):
    verify(episode)
    data = aligned(episode)
    x = torch.from_numpy(data["state"]).cuda()
    images = np.load(CACHE / f"{episode:02}.npy", mmap_mode="r", allow_pickle=False)
    n = len(x)
    if len(images) != n or not np.all(data["phase"][-40:] == "retreat"):
        raise ValueError(f"Unexpected endpoint in run {episode}")
    feats, chunks = [], []
    for start in range(0, n, 128):
        sl = slice(start, start + 128)
        rgb = torch.from_numpy(images[sl].copy()).cuda().permute(0, 1, 4, 2, 3).float() / 255
        batch = {"observation.state": x[sl]}
        for k, cam in enumerate(CAMS):
            batch["observation.images." + cam] = rgb[:, k]
        actions, hidden = predict(p, batch)
        feats.append(hidden)
        chunks.append(actions)
    feat = torch.cat(feats)
    acts = torch.cat(chunks)
    if not torch.isfinite(feat).all() or not torch.isfinite(acts).all():
        raise ValueError("nonfinite ACT output")
    print("encoded", episode, n, flush=True)
    return feat, acts, data


def fit(features, remaining):
    head = EndHead().cuda()
    opt = torch.optim.AdamW(head.parameters(), lr=.002, weight_decay=.01)
    epochs = 60
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, epochs, eta_min=2e-5)
    curve = []
    weights = torch.where(remaining <= CAP, 12., 1.)
    for epoch in range(epochs):
        err = torch.zeros((), device="cuda")
        for ids in torch.randperm(len(features), device="cuda").split(512):
            pred = head(features[ids])
            loss = torch.nn.functional.smooth_l1_loss(
                pred, remaining[ids].clamp(max=CAP), reduction="none", beta=2.)
            objective = (loss * weights[ids]).sum() / weights[ids].sum()
            opt.zero_grad(set_to_none=True)
            objective.backward()
            opt.step()
            err += loss.detach().sum()
        curve.append(dict(epoch=epoch+1, lr=opt.param_groups[0]["lr"],
                          train_smooth_l1=float(err / len(features))))
        sched.step()
    write(HERE / "training.json", curve)
    return head.eval()


def main():
    torch.manual_seed(20261219)
    directory = OUT / "pretrained_model"
    check_weights(directory)
    p = ACTPolicy.from_pretrained(directory, strict=True, local_files_only=True).cuda().eval()
    p.requires_grad_(False)
    features, targets = [], []
    for episode in TRAIN:
        f, _, _ = extract(p, episode)
        features.append(f)
        targets.append(torch.arange(len(f), 0, -1, dtype=torch.float32, device="cuda"))
    head = fit(torch.cat(features), torch.cat(targets))
    path = HERE / "end109.safetensors"
    save_file(head.state_dict(), str(path), metadata={"act": MODEL_HASH})
    saved = EndHead.load(path, "cuda")
    result = dict(train=TRAIN, validation=VAL, rows=sum(map(len, features)), epoch=109,
                  frozen=True, device=torch.cuda.get_device_name(), heldout=[])
    for ep in VAL:
        f, acts, data = extract(p, ep)
        with torch.no_grad():
            pred = saved(f)
            torch.testing.assert_close(pred, head(f))
            values = pred.cpu().numpy()
        n = len(f)
        idx = np.arange(n)
        np.savez_compressed(HERE / f"run{ep:02}.npz", windows=acts.cpu().numpy(),
                            remaining=values, target=data["action"], phase=data["phase"])
        result["heldout"].append(dict(id=ep, n=n,
            last40_mae_ticks=float(abs(values[-40:] - (n-idx)[-40:]).mean()),
            min_before_retreat=float(values[data["phase"] != "retreat"].min()),
            last_values=np.round(values[-61::5], 1).tolist()))
    write(HERE / "head_eval.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
