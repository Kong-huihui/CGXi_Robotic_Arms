import sys,time,os,math
from model import *
from importlib.metadata import version
res,bs,mode,steps=int(sys.argv[1]),int(sys.argv[2]),sys.argv[3],int(sys.argv[4])
torch.manual_seed(321)
torch.set_num_threads(4)
torch.set_float32_matmul_precision('high')
assert torch.cuda.is_bf16_supported()
path=BASE/'model.safetensors'
assert hashlib.sha256(path.read_bytes()).hexdigest()==(ROOT/'models/base.sha256').read_text().split()[0]
p=build(res,mode).train()
params=[w for w in p.model.parameters() if w.requires_grad]
total=sum(w.numel() for w in p.model.parameters())
learn=sum(w.numel() for w in params)
print('PARAMS',total,learn,mode,bs,res)
opt=torch.optim.AdamW(params,lr=1.e-5,betas=(.9,.95),fused=True)
v=next(p.model.vlm_with_expert.get_vlm_model().connector.parameters())
a=p.model.action_out_proj.weight
v0=v.detach().clone()
a0=a.detach().clone()
task='The yellow plush lies on its side, head left. Pick it up with the right arm and release it on the blue sticker.'
batch={k:torch.rand(bs,3,160,256,device='cuda') for k in CAM}
batch.update({STATE:torch.randn(bs,7,device='cuda'),ACTION:torch.randn(bs,50,7,device='cuda'),'task':[task]*bs})
def sync():
    torch.cuda.synchronize()
    return time.monotonic()
torch.cuda.reset_peak_memory_stats()
start=sync()
for i in range(steps+3):
    opt.zero_grad(set_to_none=True)
    with torch.autocast('cuda',dtype=torch.bfloat16):
        loss,_=p(batch)
    assert torch.isfinite(loss)
    loss.backward()
    torch.nn.utils.clip_grad_norm_(params,10.,error_if_nonfinite=True)
    opt.step()
    if i==2:
        start=sync()
        print('warmup OK',loss.item())
duration=sync()-start
assert len(opt.state)>0 and not torch.equal(a,a0)
if mode!='expert':assert not torch.equal(v,v0)
metrics=dict(gpu=torch.cuda.get_device_name(),total_vram_mib=torch.cuda.get_device_properties(0).total_memory//2**20,
    torch=torch.__version__,lerobot=version('lerobot'),transformers=version('transformers'),precision='bf16 autocast',optimizer='AdamW',
    synthetic=True,resolution=res,batch=bs,mode=mode,steps=steps,warmup=3,chunk=p.config.chunk_size,trainable=learn,total=total,
    action_projection_changed=not torch.equal(a,a0),connector_changed=not torch.equal(v,v0),loss=loss.item(),
    seconds=duration,frames_per_second=steps*bs/duration,
    allocated_mib=torch.cuda.max_memory_allocated()//2**20,reserved_mib=torch.cuda.max_memory_reserved()//2**20)
write(ROOT/f'run/bench_{mode}_{res}_{bs}.json',metrics)
print('BENCH',metrics)
