"""Check serialization, predictions and the offline temporal ensemble on a small held-out segment."""
import os,time,json
from pathlib import Path
import torch
from bank import OUT,OLD,act,HEIGHT,WIDTH
from dataset import StickerDataset
from validate import save_model,ensemble
from infer import load
from torch.utils.data import default_collate

@torch.no_grad()
def smoke():
    scratch=Path(os.environ['STICKER_WORK'])/'smoke'
    device='cpu'
    torch.set_num_threads(3)
    state=torch.load(OUT/'resume.pt',weights_only=True,map_location=device)
    p=act.load(OLD)
    p.load_state_dict(state['policy'],strict=True)
    p.to(device).eval()
    for k in act.KEYS:p.config.input_features[k].shape=(3,HEIGHT,WIDTH)
    dest=scratch/f"epoch_{state['history'][-1]['epoch']:02d}"
    save_model(p,dest)
    q=load(dest/'pretrained_model')
    ds=StickerDataset('validation',image_size=(WIDTH,HEIGHT))
    batch=default_collate([ds[i] for i in range(80)])
    obs={k:batch[k] for k in [act.STATE,*act.KEYS]}
    y=p.predict_action_chunk(obs)
    pred=q.predict_action_chunk(obs)
    torch.testing.assert_close(y,pred,atol=.003,rtol=.001)
    seq=ensemble(pred,q.config.temporal_ensemble_coeff)
    check=torch.cat([q.temporal_ensembler.update(pred[i:i+1]) for i in range(len(pred))])
    torch.testing.assert_close(seq,check,atol=.0005,rtol=.0001)
    assert torch.isfinite(seq).all()
    print("SMOKE_OK",dest.name,(y-pred).abs().max().item(),(seq-check).abs().max().item())
if __name__=='__main__':smoke()
