"""Reload a completed checkpoint and validate on held-out RGB. Offline, no actuation."""
import torch
import cv2
from safetensors.torch import load_file
from train import Bank, SEED, H, BATCH, ROOT, BASE, ACTION, DATA, evaluate, read, write, build
from formal import TARGET, digest

def restore(which='best'):
    if which not in ('best','last'): raise ValueError(which)
    info = read(TARGET/'summary.json')
    checkpoint = TARGET/f'{which}.safetensors'
    for path,key in [(BASE/'model.safetensors','base_sha256'), (checkpoint,which+'_sha256'),
                     (TARGET/'normalization.json','normalization_sha256')]:
        assert digest(path)==info[key]
    raw = read(TARGET/'normalization.json')
    stats = {k:{a:torch.tensor(v) for a,v in b.items()} for k,b in raw.items()}
    p = build(info['image_resolution'],'head',stats)
    weights = load_file(str(checkpoint))
    assert set(weights)=={k for k,w in p.model.named_parameters() if w.requires_grad}
    assert sum(w.numel() for w in weights.values())==info['trainable']
    current = p.model.state_dict()
    current.update(weights)
    p.model.load_state_dict(current,strict=True)
    p.reset()
    return p.eval()

@torch.inference_mode()
def dense(p,ds):
    labels = {text['task']:k for k,text in read(DATA/'prompts.json').items()}
    keys = [(i,j) for i in ds.val for j in range(len(ds.rows[i][0]))]
    rng = torch.Generator(device='cuda').manual_seed(SEED+2)
    errors,valid = [],[]
    for start in range(0,len(keys),BATCH):
        b = ds.draw(keys[start:start+BATCH],False)
        y = b.pop(ACTION)
        mask = ~b.pop('actions_id_pad')
        p.reset()
        noise = torch.randn(len(y),H,p.config.max_action_dim,device='cuda',generator=rng)
        with torch.autocast('cuda',dtype=torch.bfloat16):
            pred = p.predict_action_chunk(b,noise=noise)
        assert pred.shape==y.shape and torch.isfinite(pred).all()
        errors.append((pred.float()-y).abs().cpu())
        valid.append(mask.cpu())
    e = torch.cat(errors)
    valid = torch.cat(valid)
    def stats(mask):
        x = e[mask]
        return dict(valid_predictions=len(x),joint_deg=float(x[:,:6].mean()),
            gap_mm=float(x[:,6].mean()),per_channel_mae=x.mean(0).tolist(),
            normalized_mae=float((x/ds.stats[ACTION]['std']).mean()))
    group = {}
    for kind in labels.values():
        ids = [i for i in ds.val if labels[ds.rows[i][2]]==kind]
        assert len(ids)==2
        rows = torch.tensor([i in ids for i,_ in keys])
        group[kind] = dict(episodes=ids,**stats(valid & rows[:,None]))
    return dict(anchors=len(keys),all=stats(valid),first_10=stats(valid & (torch.arange(H)<10)),
                by_pose=group,seed=SEED+2)

def main():
    torch.set_num_threads(4)
    cv2.setNumThreads(1)
    torch.set_float32_matmul_precision('high')
    torch.manual_seed(SEED)
    info = read(TARGET/'summary.json')
    p = restore()
    ds = Bank(False)
    assert info['train_ids']==ds.train and info['validation_ids']==ds.val
    val = evaluate(p,ds)
    print('RELOADED',val)
    for k,v in val.items():
        assert abs(v-info['best'][k])<.001
    full = dense(p,ds)
    assert full['anchors']==3010
    write(TARGET/'reloaded.json',dict(checkpoint='best',best_sha256=info['best_sha256'],
        fixed=val,dense=full,source='Offline RGB from 10 validation trajectories. No rollout.'))
    ds.io.shutdown()
    print('DENSE',full['anchors'],full['all'])

if __name__=='__main__': main()
