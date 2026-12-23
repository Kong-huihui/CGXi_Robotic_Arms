"""Precompute only the frozen vision tower output. The connector stays trainable."""
from pathlib import Path
import hashlib, time
import cv2
import numpy as np
import torch
from train import OUT, SEED, Bank, CAM, BASE, ROOT, build, read, write

CACHE = ROOT / 'work/encode'
PATCHES = CACHE / 'train.bf16'
MANIFEST = CACHE / 'cache.json'
SHAPE = (2, 256, 768)

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for buf in iter(lambda:f.read(8*1024*1024), b''):
            h.update(buf)
    return h.hexdigest()

def description(ds):
    assert not any(set(ds.train).intersection(ds.val))
    assert (len(ds.train), len(ds.val)) == (90, 10)
    assert all(len(ds.rows[i][0]) == 301 for i in ds.train+ds.val)
    return dict(train=ds.train, shape=[len(ds.train)*301,*SHAPE], views=CAM,
                dtype='bfloat16', resolution=256, before_connector=True,
                base_sha256=digest(BASE/'model.safetensors'), dataset_sha256=digest(OUT/'dataset.sha256'),
                code_sha256=digest(Path(__file__)))

@torch.no_grad()
def main():
    cv2.setNumThreads(1)
    torch.set_num_threads(4)
    torch.set_float32_matmul_precision('high')
    torch.manual_seed(SEED)
    ds = Bank(False)
    meta = description(ds)
    assert meta['base_sha256'] == (ROOT/'models/base.sha256').read_text().split()[0]
    assert read(OUT/'image_audit.json')['mismatches'] == 0
    policy = build(256, 'head', ds.stats).eval()
    tower = policy.model.vlm_with_expert.get_vlm_model().vision_model
    assert not any(w.requires_grad for w in tower.parameters())
    assert all(w.requires_grad for w in policy.model.vlm_with_expert.get_vlm_model().connector.parameters())
    keys = [(i,t) for i in ds.train for t in range(301)]
    temp = PATCHES.with_suffix('.tmp')
    h = hashlib.sha256()
    tic = time.monotonic()
    with temp.open('wb') as f, torch.autocast('cuda',dtype=torch.bfloat16):
        for j in range(0,len(keys),32):
            batch = ds.draw(keys[j:j+32],False)
            images, masks = policy.prepare_images(policy.normalize_inputs(batch))
            assert len(images)==2 and all(m.all() for m in masks)
            v = torch.stack([tower(pixel_values=x.to(tower.dtype),patch_attention_mask=None).last_hidden_state
                             for x in images],1)
            if j==0: print('PATCHES', v.shape, v.dtype)
            assert v.shape[1:] == SHAPE and torch.isfinite(v).all()
            v = v.bfloat16()
            raw = v.contiguous().view(torch.uint16).cpu().numpy()
            f.write(raw)
            h.update(raw)
            if j%1600==0 or j+32>=len(keys):
                print('ENCODE',j+len(raw),len(keys),round(time.monotonic()-tic,1),flush=True)
    ds.io.shutdown()
    assert temp.stat().st_size == np.prod(meta['shape'])*2
    temp.replace(PATCHES)
    write(MANIFEST,dict(meta,cache_sha256=h.hexdigest()))
if __name__ == '__main__': main()
