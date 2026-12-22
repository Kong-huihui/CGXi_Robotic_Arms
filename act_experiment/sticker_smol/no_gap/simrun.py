"""Run the existing isolated controller/scorer, passing six angles to a separate policy."""
import json, os, subprocess, sys, traceback
import closed_loop as loop

ROOT=loop.ROOT
DEST=ROOT/'run/no_gap'
cfg=json.loads((DEST/'summary.json').read_text())
assert cfg['baseline_sha256']==loop.META['best_sha256']
assert cfg['selected_epoch']==12 and cfg['action_dim']==7 and cfg['state_dim']==6
assert json.loads((DEST/'reloaded.json').read_text())['selected_sha256']==cfg['selected_sha256']
for key in ['train_ids','validation_ids','dataset_sha256','base_sha256']:
    assert cfg[key]==loop.META[key]
loop.OUT=DEST/loop.SPLIT
# The original scorer calls the checkpoint being evaluated "best".
loop.META=dict(cfg,best_epoch=cfg['selected_epoch'],best_sha256=cfg['selected_sha256'])

class JointAgent(loop.Agent):
    def __init__(self):
        keys=('HOME','TMPDIR','XDG_RUNTIME_DIR','XDG_CACHE_HOME','XDG_CONFIG_HOME','XDG_DATA_HOME',
             'TORCH_HOME','HF_HOME','HF_HUB_OFFLINE','HF_HUB_DISABLE_TELEMETRY','PYTHONNOUSERSITE',
             'PYTHONDONTWRITEBYTECODE','OPENBLAS_NUM_THREADS','LANG','CUDA_CACHE_PATH',
             'TOKENIZERS_PARALLELISM','TRANSFORMERS_OFFLINE')
        env={k:os.environ[k] for k in keys if k in os.environ}
        env.update(PATH='/usr/bin:/bin',PYTHONPATH=str(ROOT/'packages')+':'+str(ROOT),
                   OMP_NUM_THREADS='2',MKL_NUM_THREADS='2')
        self.proc=subprocess.Popen([str(ROOT.parent/'.env/bin/python'),'-B','-u',str(ROOT/'no_gap/policy6.py')],
             env=env,cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    def predict(self,state,rgb):
        assert state.shape==(7,) and rgb.dtype==loop.np.uint8 and rgb.shape==(2,160,256,3)
        self.proc.stdin.write(b'O'+state[:6].astype('<f4').tobytes()+rgb.tobytes())
        self.proc.stdin.flush()
        data=self.proc.stdout.read(loop.HORIZON*7*4)
        if len(data)!=loop.HORIZON*7*4:raise RuntimeError('Policy pipe terminated')
        return loop.np.frombuffer(data,dtype='<f4').reshape(loop.HORIZON,7).copy()

if __name__=='__main__':
    loop.Agent=JointAgent
    try:loop.main()
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    loop.sim.app.close()
