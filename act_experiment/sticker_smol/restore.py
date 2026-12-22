"""Restore the trained modules onto the verified SmolVLA base. Offline validation only."""
import json,hashlib,torch
from model import ROOT,BASE,build,write
from train import evaluate,Bank,SEED
from safetensors.torch import load_file
HERE=ROOT/'run/pilot'
def restore():
    info=json.loads((HERE/'summary.json').read_text())
    for path,key in [(BASE/'model.safetensors','base_sha256'),(HERE/'tuned.safetensors','tuned_sha256')]:
        assert hashlib.sha256(path.read_bytes()).hexdigest()==info[key]
    raw=json.loads((HERE/'normalization.json').read_text())
    stats={k:{a:torch.tensor(v) for a,v in b.items()} for k,b in raw.items()}
    p=build(256,'head',stats)
    weights=load_file(str(HERE/'tuned.safetensors'))
    assert set(weights)=={k for k,w in p.model.named_parameters() if w.requires_grad}
    current=p.model.state_dict()
    current.update(weights)
    p.model.load_state_dict(current,strict=True)
    p.reset()
    return p.eval()
if __name__=='__main__':
    torch.set_num_threads(4)
    torch.set_float32_matmul_precision('high')
    torch.manual_seed(SEED)
    p=restore()
    ds=Bank(False)
    target=json.loads((HERE/'summary.json').read_text())['after']
    result=evaluate(p,ds)
    assert result['anchors']==target['anchors'] and abs(result['normalized_mae']-target['normalized_mae'])<.001
    write(HERE/'reloaded.json',result)
    print('RESTORED',result)
