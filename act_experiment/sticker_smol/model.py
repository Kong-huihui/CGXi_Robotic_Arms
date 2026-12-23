from pathlib import Path
import json,hashlib
import torch
from safetensors.torch import load_file
from lerobot.policies.smolvla.modeling_smolvla import SmolVLAPolicy,SmolVLAConfig
from lerobot.configs.types import FeatureType,PolicyFeature
from lerobot.configs.policies import PreTrainedConfig
ROOT=Path(__file__).resolve().parent
CAM=['observation.images.overhead','observation.images.right_wrist']
STATE='observation.state'
ACTION='action'
BASE=ROOT/'models/base'
def write(path,obj):
    tmp=path.with_suffix('.part')
    tmp.write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
    tmp.replace(path)

def build(res=256,mode='head',stats=None):
    cfg=PreTrainedConfig.from_pretrained(str(BASE),local_files_only=True)
    cfg.vlm_model_name=str(ROOT/'models/vlm')
    cfg.load_vlm_weights=False
    cfg.push_to_hub=False
    cfg.resize_imgs_with_padding=(res,res)
    cfg.input_features={STATE:PolicyFeature(FeatureType.STATE,(7,)),**{k:PolicyFeature(FeatureType.VISUAL,(3,160,256)) for k in CAM}}
    cfg.output_features={ACTION:PolicyFeature(FeatureType.ACTION,(7,))}
    cfg.train_expert_only=mode!='full'
    cfg.freeze_vision_encoder=mode!='full'
    if stats is None:stats={k:{'mean':torch.zeros(7),'std':torch.ones(7)} for k in (STATE,ACTION)}
    p=SmolVLAPolicy(cfg,stats)
    weights=load_file(str(BASE/'model.safetensors'))
    assert weights and all(k.startswith('model.') for k in weights)
    p.model.load_state_dict({k[len('model.'):]:v for k,v in weights.items()},strict=True)
    del weights
    if mode=='head':p.model.vlm_with_expert.get_vlm_model().connector.requires_grad_(True)
    if mode=='full':
        p.model.vlm_with_expert.vlm.requires_grad_(True)
        p.model.vlm_with_expert.vlm.lm_head.requires_grad_(False)
    for w in p.model.parameters():
        if not w.requires_grad:w.data=w.data.bfloat16()
    return p.cuda()
