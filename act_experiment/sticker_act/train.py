"""Train a separate sticker checkpoint using the installed LeRobot ACT implementation."""
import os, sys, time, math, json, shutil, hashlib
from importlib.metadata import version
import torch
from bank import ROOT, OUT, DATA, OLD, Bank, act, HEIGHT, WIDTH, SEED, write, sha

EPOCHS=20
BATCH=128
LR=6e-5
VISION_LR=6e-6
CHUNK=40
KEY_JOINTS=[i for i in range(14) if i%7!=6]

@torch.no_grad()
def adapt(policy,train):
    """Change physical-unit normalization using train data only. Preserve familiar ranges."""
    model=policy.model
    sx=policy.normalize_inputs.buffer_observation_state
    sy=policy.normalize_targets.buffer_action
    uy=policy.unnormalize_outputs.buffer_action
    # Rebase the linear maps where the old distributions were non-degenerate.
    for source,stats,inputs,output in (
        (train.states,sx,[model.encoder_robot_state_input_proj,model.vae_encoder_robot_state_input_proj],None),
        (train.actions,sy,[model.vae_encoder_action_input_proj],model.action_head)):
        mean=source.mean(0)
        std=source.std(0).clamp_min(.01)
        assert (std>1.).all()
        om,osd=stats['mean'].clone(),stats['std'].clone()
        constant=osd<.1
        assert torch.where(constant)[0].tolist()==[12]
        for layer in inputs:
            shift=(mean-om)/osd
            shift[constant]=0.
            layer.bias.add_(layer.weight@shift)
            layer.weight.mul_(torch.where(constant,1.,std/osd))
        if output is not None:
            output.weight.mul_((osd/std)[:,None])
            output.bias.copy_((output.bias*osd+om-mean)/std)
            uy['mean'].copy_(mean)
            uy['std'].copy_(std)
        stats['mean'].copy_(mean)
        stats['std'].copy_(std)
    for k in act.KEYS: policy.config.input_features[k].shape=(3,HEIGHT,WIDTH)
    policy.config.optimizer_lr=LR
    policy.config.optimizer_lr_backbone=VISION_LR

def build(train):
    policy=act.load(OLD).cuda()
    assert list(policy.config.image_features)==act.KEYS and policy.config.chunk_size==CHUNK
    adapt(policy,train)
    policy.model.backbone.requires_grad_(True).to(memory_format=torch.channels_last)
    policy.model.encoder_img_feat_input_proj.requires_grad_(True)
    assert all(p.requires_grad for p in policy.model.parameters())
    groups=policy.get_optim_params()
    assert {id(p) for p in groups[1]['params']}=={id(p) for p in policy.model.backbone.parameters()}
    return policy,torch.optim.AdamW(groups,lr=LR,weight_decay=1.e-4,fused=True)

def main():
    start=time.monotonic()
    for path in (ROOT,OLD,DATA/'data',ROOT.parent/'.env'):
        assert os.statvfs(path).f_flag & os.ST_RDONLY
    assert not (OUT/'pretrained_model').exists(), "Existing weights preserved"
    assert torch.cuda.is_available()
    torch.manual_seed(SEED)
    torch.set_num_threads(4)
    torch.set_float32_matmul_precision('high')
    parent=sha(OLD/'pretrained_model/model.safetensors')
    assert parent==json.loads((OLD/'summary.json').read_text())['model_sha256']
    print('DEVICE',torch.cuda.get_device_name(),'torch',torch.__version__,'lerobot',version('lerobot'))
    train=Bank('train',30000)
    valid=Bank('validation',0)
    assert set(train.ids).isdisjoint(valid.ids) and sorted(train.ids+valid.ids)==list(range(200))
    assert len({tuple(m['start_center'][:2]) for m in train.meta+valid.meta})==200
    policy,opt=build(train)
    original={k:p.detach().clone() for k,p in policy.model.named_parameters()}
    total=sum(p.numel() for p in original.values())
    steps=math.ceil(train.n/BATCH)*EPOCHS
    def lr_scale(k):
        if k<300:return (k+1)/300
        return .05+.95*.5*(1+math.cos(math.pi*(k-300)/(steps-300)))
    scheduler=torch.optim.lr_scheduler.LambdaLR(opt,lr_scale)
    cfg=dict(epochs=EPOCHS,batch=BATCH,lr=LR,vision_lr=VISION_LR,trainable=total,
             visual_parameters=sum(p.numel() for p in policy.model.backbone.parameters()),
             parent=parent,framework='LeRobot ACT',lerobot_version=version('lerobot'),
             resolution=[WIDTH,HEIGHT],fps=20,train_steps=train.n,validation_steps=valid.n,
             train_ids=train.ids,validation_ids=valid.ids,chunk=CHUNK,seed=SEED,
             target_updates=steps,gpu=torch.cuda.get_device_name(),visual_cache=False,
             input_normalization='training episodes only',manifest_sha256=sha(DATA/'results/sha256.txt'))
    print('CONFIG',total,steps,train.actions.std(0).tolist())
    write(OUT/'settings.json',cfg)
    execute(train,valid,policy,opt,scheduler,original,cfg,start)

def execute(train,valid,policy,opt,scheduler,original,cfg,start):
    # Limit autocast to the ResNet. Continuous action prediction and the VAE loss stay float32.
    cnn=policy.model.backbone
    cnn_forward=cnn.forward
    def mixed_cnn(rgb):
        with torch.autocast("cuda",dtype=torch.bfloat16):
            feature=cnn_forward(rgb)["feature_map"]
        return {"feature_map":feature.float()}
    history=[]
    first=1
    last=OUT/'resume.pt'
    if last.exists():
        state=torch.load(last,weights_only=True,map_location="cuda")
        assert state['cfg']==cfg
        policy.load_state_dict(state['policy'])
        opt.load_state_dict(state['optimizer'])
        scheduler.load_state_dict(state['schedule'])
        torch.random.set_rng_state(state['cpu_rng'].cpu())
        torch.cuda.set_rng_state(state['gpu_rng'].cpu())
        history=state['history']
        first=history[-1]['epoch']+1
        print("RESUME",first)
        del state
    # LeRobot reduces L1 over all axes. A wrist stationary in 88% of episodes
    # got stuck at zero. From epoch seven use a continuous loss for that one axis.
    captured=[]
    def output_hook(module,args,output):
        if module.training: captured.append(output)
    handle=policy.model.action_head.register_forward_hook(output_hook)
    offsets=torch.arange(CHUNK,device="cuda")
    start_train=time.monotonic()
    for epoch in range(first,EPOCHS+1):
        policy.train()
        cnn.forward=mixed_cnn
        tic=time.monotonic()
        sum_loss=0.
        sum_act=0.
        wrist_error=0.
        for j,ids in enumerate(torch.randperm(train.n).split(BATCH)):
            idx=ids.cuda(non_blocking=True)
            batch=act.observation(train.fetch(ids),train.states[idx])
            mask=torch.rand(len(idx),1,1,1,device='cuda')<.75
            for k in act.KEYS:
                jitter=torch.empty_like(mask,dtype=torch.float32).uniform_(-.02,.02)
                batch[k].mul_(1+mask*jitter).clamp_(0.,1.)
            positions=idx[:,None]+offsets
            ends=train.ends[idx,None]
            batch['action']=train.actions[torch.minimum(positions,ends-1)]
            batch['action_is_pad']=positions>=ends
            opt.zero_grad(set_to_none=True)
            loss,info=policy(batch)
            sum_act+=float(loss.detach())*len(ids)
            pred=captured.pop()
            norm=policy.normalize_targets.buffer_action
            desired=(batch['action'][...,12]-norm['mean'][12])/norm['std'][12]
            mask=(~batch['action_is_pad']).float()
            diff=pred[...,12]-desired
            absolute=diff.abs()*mask
            wrist_error+=float((absolute.detach()*norm['std'][12]).mean())*len(ids)
            if epoch>=7:
                rotated=(batch['action'][...,12].abs()>1.).float()
                smooth=torch.nn.functional.smooth_l1_loss(pred[...,12],desired,reduction='none',beta=.16)
                loss=loss-absolute.mean()/14.+(.08*smooth*mask*(1+1.5*rotated)).mean()
            loss.backward()
            if j==0 and epoch==first:
                norms={k:p.grad.norm().item() for k,p in policy.model.named_parameters()
                       if k.startswith(('backbone.','encoder_img_feat_input_proj.'))}
                assert all(math.isfinite(v) and v>0 for v in norms.values())
                write(OUT/'visual_gradients.json',norms)
                print('GRADIENTS',len(norms),min(norms.values()),max(norms.values()))
            torch.nn.utils.clip_grad_norm_(policy.parameters(),1.,error_if_nonfinite=True)
            opt.step()
            scheduler.step()
            sum_loss+=float(loss.detach())*len(ids)
            if (epoch==first and j in (0,20,100)) or j%200==199:
                print('STEP',epoch,j+1,round(sum_loss/min(train.n,(j+1)*BATCH),6),round(time.monotonic()-tic,2),
                      round(torch.cuda.max_memory_allocated()/2**20))
        cnn.forward=cnn_forward
        policy.eval()
        row=dict(epoch=epoch,act_loss=sum_act/train.n,wrist_deg=wrist_error/train.n,updates=scheduler.last_epoch,loss=sum_loss/train.n,lr=opt.param_groups[0]['lr'],
                 seconds=round(time.monotonic()-tic,2),gpu_peak_mib=round(torch.cuda.max_memory_allocated()/2**20))
        history.append(row)
        state=dict(policy=policy.state_dict(),optimizer=opt.state_dict(),schedule=scheduler.state_dict(),
                   history=history,cfg=cfg,cpu_rng=torch.random.get_rng_state(),gpu_rng=torch.cuda.get_rng_state())
        torch.save(state,OUT/'resume.tmp')
        (OUT/'resume.tmp').replace(last)
        write(OUT/'history.json',history)
        print('EPOCH',row)
        if epoch%5==0:
            from validate import evaluate,save_model
            dest=OUT/f"epoch_{epoch:02d}"
            save_model(policy,dest)
            row['validation']=evaluate(policy,valid,dest)
            write(OUT/'history.json',history)
            print('VALIDATION',epoch,row['validation'])
    handle.remove()
    assert scheduler.last_epoch==cfg['target_updates']
    from validate import finish
    finish(policy,valid,original,history,sum(h["seconds"] for h in history))
    print('DONE',round(time.monotonic()-start_train,1))

if __name__=='__main__':main()
