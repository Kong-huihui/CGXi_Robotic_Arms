"""Isaac Sim diagnostic only. Do not mix these interventions into ACT results."""
import os
import sys
import json
import traceback
import hashlib
from test import run_one, Factory, sim, Case, ARGS, Inference, ROOT, DATA

class WristFixed(Inference):
    def predict(self,state,rgb):
        command=super().predict(state,rgb).copy()
        command[12]=0.
        return command

def main():
    epoch=int(ARGS[0])
    folder=ROOT/f'run/epoch_{epoch:02d}'
    model=folder/'pretrained_model'
    digest=hashlib.sha256((model/'model.safetensors').read_bytes()).hexdigest()
    client=WristFixed(model)
    f=Factory(rgb=True)
    try:
        for i in (list(map(int,ARGS[1:])) or [24,25,56,57]):
            name=f'episode_{i:03d}'
            ref=json.loads((folder/'simulation'/name/'score.json').read_text())
            assert ref['model_sha256']==digest
            info=json.loads((DATA/name/'episode.json').read_text())
            assert info['split']=='validation' and info['case']['kind']!='crown_right'
            dst=ROOT/f'run/diagnostics/epoch_{epoch:02d}_fixed_j6'/name
            dst.mkdir(parents=True,exist_ok=True)
            result=dst/'ablation.json'
            if result.exists():continue
            score=run_one(f,Case(**info['case']),client,dst)
            score.update(episode=i,epoch=epoch,model_sha256=digest,
                         intervention='Only right J6 command clamped to 0 deg on every control point',
                         baseline_success=ref['success'],baseline_handoff=ref['handoff'])
            result.write_text(json.dumps(score,indent=2)+'\n')
            print('ABLATION',i,score['lifted'],score['handoff'],score['success'],score['seconds'],flush=True)
    finally:
        f.close()
        client.close()

if __name__=='__main__':
    try:main()
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    sim.app.close()
