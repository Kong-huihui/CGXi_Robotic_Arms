"""Text/image inference only. SSH pipe exchanges no executable commands."""
import base64
from copy import deepcopy
from io import BytesIO
from unittest.mock import patch
import json
import sys
import time

from PIL import Image


def grouped(delta):
    """Limit prefill scratch space. These heads have independent recurrent states."""
    def run(query,key,value,g,beta,initial_state=None,**kwargs):
        import torch
        chunks = []
        states = []
        for i in range(0,query.size(2),8):
            state = initial_state[:,i:i+8] if initial_state is not None else None
            part,new = delta(query[:,:,i:i+8],key[:,:,i:i+8],value[:,:,i:i+8],
                             g=g[:,:,i:i+8],beta=beta[:,:,i:i+8],initial_state=state,**kwargs)
            chunks.append(part)
            if new is not None:
                states.append(new)
        return torch.cat(chunks,dim=2),torch.cat(states,dim=1) if states else None
    return run


def normalize(messages):
    messages = deepcopy(messages)
    for msg in messages:
        for call in msg.get("tool_calls",[]):
            fn = call["function"]
            if isinstance(fn["arguments"],str):
                fn["arguments"] = json.loads(fn["arguments"])
        if isinstance(msg.get("content"),list):
            for part in msg["content"]:
                if part["type"] == "image_url":
                    data = part.pop("image_url")["url"]
                    assert data.startswith("data:image/jpeg;base64,")
                    part.update(type="image",image=Image.open(BytesIO(base64.b64decode(data.split(",",1)[1]))).convert("RGB"))
    return messages


class Model:
    def __init__(self, folder):
        import torch
        from transformers import AutoProcessor,Qwen3_5ForConditionalGeneration
        self.processor = AutoProcessor.from_pretrained(folder,local_files_only=True)
        self.model = Qwen3_5ForConditionalGeneration.from_pretrained(
            folder,local_files_only=True,dtype=torch.bfloat16,device_map={"":"cuda:0"},
            attn_implementation="sdpa").eval()
        self.device = torch.cuda.get_device_name()

    def __call__(self,messages,tools,max_tokens):
        import torch
        start = time.perf_counter()
        inp = self.processor.apply_chat_template(normalize(messages),tools=tools,
            tokenize=True,add_generation_prompt=True,return_dict=True,return_tensors="pt",
            enable_thinking=False).to(self.model.device)
        n = inp.input_ids.shape[1]
        from transformers.models.qwen3_5 import modeling_qwen3_5 as qwen
        delta = qwen.torch_chunk_gated_delta_rule
        with torch.inference_mode(), patch.object(qwen,"torch_chunk_gated_delta_rule",
                                                  grouped(delta) if n>8192 else delta):
            output = self.model.generate(**inp,max_new_tokens=max_tokens,do_sample=False,use_cache=True)
        tail = output[0,n:]
        return dict(raw=self.processor.decode(tail,skip_special_tokens=False),
                    prompt_tokens=n,tokens=len(tail),seconds=round(time.perf_counter()-start,3))


if __name__=="__main__":
    model = Model(sys.argv[1])
    print(json.dumps({"ready": model.device}),flush=True)
    for line in sys.stdin:
        print(json.dumps(model(**json.loads(line))),flush=True)
