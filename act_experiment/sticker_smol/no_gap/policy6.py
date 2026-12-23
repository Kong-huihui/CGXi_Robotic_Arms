"""Model side of an offline pipe. The only observations are task, RGB and six joint angles."""
import contextlib
import json
import sys
import numpy as np
import torch
from ablate import restore, DEST
from model import CAM, STATE

def exact(stream,size):
    buf=stream.read(size)
    if len(buf)!=size: raise EOFError('Short observation')
    return buf

@torch.inference_mode()
def serve(inp,out):
    torch.set_num_threads(2)
    torch.set_float32_matmul_precision('high')
    torch.manual_seed(20261213)
    meta=json.loads((DEST/'summary.json').read_text())
    assert meta['selected_epoch']==12
    p=restore()
    assert p.config.chunk_size==50 and p.config.n_obs_steps==1
    rng=torch.Generator(device='cuda').manual_seed(20261213)
    z=torch.randn(2,50,p.config.max_action_dim,device='cuda',generator=rng)
    noise=torch.cat([z,-z])
    n=len(noise)
    out.write(('READY '+meta['selected_sha256']+'\n').encode())
    out.flush()
    task=None
    while True:
        op=inp.read(1)
        if not op or op==b'Q':return
        if op==b'R':
            task=inp.readline().decode().strip()
            assert task
            p.reset()
            continue
        if op!=b'O' or not task:raise ValueError('Invalid request')
        state=np.frombuffer(exact(inp,6*4),dtype='<f4').copy()
        rgb=np.frombuffer(exact(inp,2*160*256*3),dtype=np.uint8).reshape(2,160,256,3).copy()
        views=torch.from_numpy(rgb).cuda().permute(0,3,1,2).float()/255.
        batch={STATE:torch.from_numpy(state).cuda()[None].expand(n,-1),'task':[task]*n}
        for key,x in zip(CAM,views):batch[key]=x[None].expand(n,-1,-1,-1)
        with torch.autocast('cuda',dtype=torch.bfloat16):
            sampled=p.predict_action_chunk(batch,noise=noise.clone())
        assert sampled.shape==(n,50,7) and torch.isfinite(sampled).all()
        chunk=sampled.float().mean(dim=0).cpu().numpy()
        out.write(chunk.astype('<f4').tobytes())
        out.flush()

if __name__=='__main__':
    output=sys.stdout.buffer
    with contextlib.redirect_stdout(sys.stderr):
        serve(sys.stdin.buffer,output)
