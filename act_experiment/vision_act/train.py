"""End-to-end LeRobot ACT fine-tuning. Read all demonstrations and the parent model in place."""
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time

import torch

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent / "side_training"
EXPANDED = os.getenv("VISION_RUN") == "expanded"
OUT = ROOT / ("expanded" if EXPANDED else "results")
sys.path.insert(0, str(BASE))
import learn as source
from learn import act

EPOCHS = 20
BATCH = 96
VISUAL_LR = 1.e-6
POLICY_LR = 8.e-6
JITTER = .015
PROJECTION = "model.encoder_img_feat_input_proj."
VISION = "model.backbone."


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def vision_section(name):
    if name.startswith(VISION):
        return name[len(VISION):].split(".")[0]
    if name.startswith(PROJECTION):
        return "projection"
    return "policy"


def inspect_update(policy, original):
    stats = {}
    for name, p in policy.named_parameters():
        if not p.requires_grad:
            assert torch.equal(p, original[name])
            continue
        key = vision_section(name)
        values = stats.setdefault(key, dict(parameters=0, tensors=0, changed=0,
                                             delta_sq=0., original_sq=0.))
        with torch.no_grad():
            delta = p - original[name]
            assert torch.isfinite(delta).all()
            changed = int(torch.count_nonzero(delta).item())
            if key != "policy":
                assert changed > 0, name
            values["parameters"] += p.numel()
            values["tensors"] += 1
            values["changed"] += changed
            values["delta_sq"] += delta.square().sum().item()
            values["original_sq"] += original[name].square().sum().item()
    for values in stats.values():
        values["relative_l2"] = math.sqrt(values.pop("delta_sq") / values.pop("original_sq"))
        assert values["relative_l2"] > 0
    return stats


def train():
    start = time.monotonic()
    for path in (ROOT, BASE, act.DATA, ROOT.parent / ".env", BASE / "results"):
        assert os.statvfs(path).f_flag & os.ST_RDONLY, path
    assert act.DEVICE == "cuda"
    assert not (OUT / "pretrained_model").exists(), "Existing vision checkpoint preserved"
    torch.manual_seed(act.SEED)
    torch.set_float32_matmul_precision("high")
    old = json.loads((source.RUN / "summary.json").read_text())
    parent_sha = sha(source.RUN / "pretrained_model/model.safetensors")
    assert parent_sha == old["model_sha256"] and old["trained"]["train_ids"] == source.TRAIN
    policy = act.load(source.RUN)
    policy.model.backbone.requires_grad_(True).to(memory_format=torch.channels_last)
    policy.model.encoder_img_feat_input_proj.requires_grad_(True)
    policy.config.optimizer_lr = POLICY_LR
    policy.config.optimizer_lr_backbone = VISUAL_LR
    groups = policy.get_optim_params()
    vision_params = list(policy.model.backbone.parameters())
    assert {id(p) for p in groups[1]["params"]} == {id(p) for p in vision_params}
    # LeRobot also represents the fixed observation/action means and stds as Parameters.
    assert all(p.requires_grad for p in policy.model.parameters())
    assert all(k.startswith(("normalize_", "unnormalize_")) for k,p in policy.named_parameters() if not p.requires_grad)
    total = sum(p.numel() for p in policy.parameters() if p.requires_grad)
    assert sum(p.numel() for g in groups for p in g["params"]) == total
    initial = {k: p.detach().clone() for k, p in policy.named_parameters()}
    opt = torch.optim.AdamW(groups, lr=POLICY_LR, weight_decay=policy.config.optimizer_weight_decay, fused=True)
    raw = source.data()
    test_ids = list(old["trained"]["held_out"])
    if EXPANDED:
        from positions import TEST, augment_dataset
        assert os.statvfs(ROOT / "data").f_flag & os.ST_RDONLY
        raw = augment_dataset(raw, source, ROOT)
        test_ids.extend(TEST)
    images, x, y, ends, records = raw
    train_ids = [r["episode"] for r in records]
    assert set(train_ids).isdisjoint(test_ids)
    n = len(x)
    steps = EPOCHS * math.ceil(n / BATCH)
    offsets = torch.arange(act.CHUNK, device=x.device)
    config = dict(parent_sha256=parent_sha, parent_epochs=old["trained"]["epochs"],
                  seed=act.SEED, train_ids=train_ids, held_out=test_ids,
                  starts=[dict(episode=r["episode"],x_mm=round(1000*r["start"][0]),
                               y_mm=round(1000*r["start"][1]),side=r.get("side", False)) for r in records],
                  framework=old["trained"]["framework"], version=old["trained"]["version"],
                  gpu=torch.cuda.get_device_name(), frames=n, batch=BATCH, epochs=EPOCHS,
                  steps=steps, chunk_size=act.CHUNK, hz=20, trainable=total,
                  backbone="ResNet18 with FrozenBatchNorm2d", feature_cache=False,
                  vision_parameters=sum(p.numel() for p in vision_params),
                  lr_vision=VISUAL_LR, lr_policy=POLICY_LR, brightness_range=JITTER,
                  brightness_probability=.75, input_hw=[act.H, act.W])
    print("CONFIG", json.dumps(config))
    def lr_scale(i):
        if i < 100:
            return (i + 1) / 100
        return .05 + .95 * .5 * (1 + math.cos(math.pi * (i-100) / (steps-100)))
    scheduler = torch.optim.lr_scheduler.LambdaLR(opt, lr_scale)
    history = []
    grad_check = {}
    torch.cuda.synchronize()
    train_start = time.monotonic()
    for epoch in range(1, EPOCHS + 1):
        policy.train()
        losses = 0.
        for batch_no, ix in enumerate(torch.randperm(n, device=x.device).split(BATCH)):
            batch = act.observation(images[ix], x[ix])
            # Small per-camera brightness variations. Keep a quarter of the samples clean.
            mask = torch.rand(len(ix), 1, 1, 1, device=x.device) < .75
            for name in act.KEYS:
                gain = torch.empty_like(mask, dtype=torch.float32).uniform_(-JITTER, JITTER)
                batch[name].mul_(1 + mask * gain).clamp_(0., 1.)
            targets = ix[:, None] + offsets
            limit = ends[ix, None]
            batch[act.ACTION] = y[torch.minimum(targets, limit - 1)]
            batch["action_is_pad"] = targets >= limit
            opt.zero_grad(set_to_none=True)
            loss, info = policy(batch)
            loss.backward()
            if epoch == 1 and batch_no == 0:
                for name, p in policy.named_parameters():
                    if vision_section(name) != "policy":
                        assert p.grad is not None, name
                        norm = p.grad.norm().item()
                        assert math.isfinite(norm) and norm > 0, name
                        grad_check[name] = norm
                print("GRADIENT_CHECK", len(grad_check), min(grad_check.values()), max(grad_check.values()))
            torch.nn.utils.clip_grad_norm_(policy.parameters(), 1., error_if_nonfinite=True)
            opt.step()
            scheduler.step()
            losses += loss.item() * len(ix)
        row = dict(epoch=epoch, loss=losses/n, seconds=round(time.monotonic()-train_start,2),
                   steps=scheduler.last_epoch, peak_mib=round(torch.cuda.max_memory_allocated()/2**20))
        print("EPOCH", row)
        history.append(row)
        act.write(OUT / "training.json", dict(config=config, log=history, gradient_norms=grad_check))
    assert scheduler.last_epoch == steps
    policy.eval()
    torch.set_float32_matmul_precision("highest")
    torch.backends.cudnn.allow_tf32 = False
    policy.save_pretrained(OUT / "pretrained_model")
    saved = act.load(OUT)
    updates = inspect_update(saved, initial)
    for k,p in policy.named_parameters():
        assert torch.equal(p, saved.get_parameter(k)), k
    ids = [0, 400, 8640, n-1]
    sample = act.observation(images[ids], x[ids])
    with torch.no_grad():
        a, b = policy.predict_action_chunk(sample), saved.predict_action_chunk(sample)
        assert torch.allclose(a, b, atol=.005, rtol=.001)
    files = [Path("pretrained_model") / name for name in ("model.safetensors", "config.json")]
    hashes = {str(p): sha(OUT / p) for p in files}
    assert hashes[str(files[0])] != parent_sha
    act.write(OUT / "updates.json", dict(sections=updates, sha256=hashes,
              reload_max_diff=(a-b).abs().max().item(), elapsed_s=round(time.monotonic()-start,2)))
    (OUT / "weights.sha256").write_text("".join(f"{h}  {path}\n" for path,h in hashes.items()))
    print("VERIFIED", json.dumps(updates))
    print("SAVED", hashes)

if __name__ == "__main__":
    train()
