"""Per-episode inference on held out observations, converted back to degrees and millimetres."""
import json
import shutil
import numpy as np
import torch
from bank import act,OUT,write,sha

def save_model(policy,dest):
    dest.mkdir(exist_ok=True,parents=True)
    out=dest/'pretrained_model'
    if not out.exists():
        policy.save_pretrained(dest/'staging')
        (dest/'staging').rename(out)
    (dest/'weights.sha256').write_text(''.join(f"{sha(p)}  pretrained_model/{p.name}\n" for p in sorted(out.glob('*'))))

def ensemble(chunks,coeff):
    # The default ACT ensemble assigns higher weight to the oldest chunk.
    n,h,d=chunks.shape
    weights=torch.exp(coeff*torch.arange(h,device=chunks.device))
    acc=chunks.new_zeros(n,d)
    den=chunks.new_zeros(n,1)
    for lag in range(h):
        acc[lag:]+=chunks[:n-lag,lag]*weights[lag]
        den[lag:]+=weights[lag]
    return acc/den

def mae(err):
    return {'joint_deg':err[...,act.ARM].abs().mean().item(),'gap_mm':err[...,act.GAP].abs().mean().item()}

@torch.no_grad()
def evaluate(policy,valid,dest):
    policy.eval()
    chunks=torch.cat([policy.predict_action_chunk(act.observation(valid.fetch(ids),valid.states[ids.cuda()]))
                      for ids in torch.arange(valid.n).split(96)])
    assert torch.isfinite(chunks).all()
    all_preds=[]
    rows=[]
    for i,(a,b) in enumerate(zip(valid.offsets,valid.offsets[1:])):
        pred=ensemble(chunks[a:b],policy.config.temporal_ensemble_coeff)
        if i==0:
            policy.reset()
            online=torch.cat([policy.temporal_ensembler.update(chunks[t:t+1]) for t in range(a,a+80)])
            torch.testing.assert_close(pred[:80],online,atol=.0005,rtol=1e-4)
            policy.reset()
        all_preds.append(pred)
        rows.append({'episode':valid.ids[i],'kind':valid.meta[i]['case']['kind'],
                     'frames':b-a,**mae(pred-valid.actions[a:b])})
    y=torch.cat(all_preds)
    error=y-valid.actions
    score=mae(error)
    score['norm_mae']=(error.abs()/policy.normalize_targets.buffer_action['std']).mean().item()
    horizons={}
    for h in [0,9,19,39]:
        t=torch.arange(valid.n,device=y.device)
        t=t[t+h<valid.ends]
        gt=valid.actions[t+h]
        horizons[h+1]={'prediction':mae(chunks[t,h]-gt),'hold':mae(valid.states[t]-gt)}
    np.savez_compressed(dest/'offline.npz',offsets=valid.offsets,ids=valid.ids,
                        ensemble=y.cpu().numpy(),targets=valid.actions.cpu().numpy())
    write(dest/'validation.json',dict(ensemble=score,horizons=horizons,episodes=rows))
    return score

@torch.no_grad()
def finish(policy,valid,original,history,seconds):
    candidates=sorted(OUT.glob('epoch_*/validation.json'))
    best=min(candidates,key=lambda p:json.loads(p.read_text())['ensemble']['norm_mae']).parent
    assert len(candidates)==4
    saved=act.load(best)
    assert saved.config.input_features[act.KEYS[0]].shape[-2:]==(120,192) or list(saved.config.input_features[act.KEYS[0]].shape[-2:])==[120,192]
    sections={}
    for name,p in saved.model.named_parameters():
        before=original[name]
        delta=p-before
        assert torch.isfinite(p).all()
        section='vision' if name.startswith('backbone.') else 'projection' if name.startswith('encoder_img_feat_input_proj.') else 'other'
        section=sections.setdefault(section,dict(tensors=0,parameters=0,changed=0,norm=0.,diff=0.))
        section['tensors']+=1
        section['parameters']+=p.numel()
        changed=torch.count_nonzero(delta).item()
        if name.startswith(('backbone.','encoder_img_feat_input_proj.')):assert changed>0
        section['changed']+=changed
        section['norm']+=before.square().sum().item()
        section['diff']+=delta.square().sum().item()
    for row in sections.values():row['relative_change']=(row.pop('diff')/row.pop('norm'))**.5
    shutil.copytree(best/'pretrained_model',OUT/'pretrained_model')
    shutil.copyfile(best/'weights.sha256',OUT/'weights.sha256')
    final=act.load(OUT)
    ids=torch.tensor([0,100,385,valid.n-1])
    obs=act.observation(valid.fetch(ids),valid.states[ids.cuda()])
    y=saved.predict_action_chunk(obs)
    y2=final.predict_action_chunk(obs)
    assert torch.isfinite(y).all()
    torch.testing.assert_close(y,y2,atol=.002,rtol=.0001)
    write(OUT/'summary.json',dict(best=best.name,epochs=len(history),seconds=round(seconds,2),
        parameters=sections,validation=json.loads((best/'validation.json').read_text())['ensemble'],
        max_reload_delta=(y-y2).abs().max().item(),model_sha256=sha(OUT/'pretrained_model/model.safetensors')))
    print("VERIFIED",best.name,sections)
