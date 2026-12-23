"""Unassisted inference. No teacher, disturbance or access to the object pose in the policy."""
import os,sys,subprocess,traceback
from design import EXP,PARENT,CFG,ROOT,DEST,MODEL,read,write
from no_gap.simrun import loop,JointAgent
import fresh
parent=os.environ.get('STAND_PARENT')=='1'
if parent:
    meta=CFG
    service=ROOT/'recovery/serve.py'
    dest=EXP/'parent'
else:
    meta=read(DEST/'summary.json')
    assert meta['parent_sha256']==CFG['selected_sha256'] and meta['model']==MODEL
    assert meta['selected_sha256']==read(DEST/'verified.json')['sha256']
    service=ROOT/'standing/serve.py'
    dest=DEST
loop.META=dict(meta,best_epoch=meta['selected_epoch'],best_sha256=meta['selected_sha256'])
if parent or os.environ.get('STAND_FRESH')=='1':
    loop.ROOT=fresh.FOLDER
    loop.SPLIT='fresh'
    loop.IDS=fresh.IDS
    loop.META['fresh_ids']=fresh.IDS
loop.OUT=dest/loop.SPLIT
assert all(not (loop.OUT/f'episode_{i:03}').exists() for i in map(int,loop.ARGS))
class Agent(JointAgent):
    def __init__(self):
        keys=('HOME','TMPDIR','XDG_RUNTIME_DIR','XDG_CACHE_HOME','XDG_CONFIG_HOME','XDG_DATA_HOME',
             'TORCH_HOME','HF_HOME','HF_HUB_OFFLINE','HF_HUB_DISABLE_TELEMETRY','PYTHONNOUSERSITE',
             'PYTHONDONTWRITEBYTECODE','OPENBLAS_NUM_THREADS','LANG','CUDA_CACHE_PATH',
             'TOKENIZERS_PARALLELISM','TRANSFORMERS_OFFLINE','REC_MODEL')
        env={k:os.environ[k] for k in keys if k in os.environ}
        env.update(PATH='/usr/bin:/bin',PYTHONPATH=':'.join(map(str,[ROOT/'packages',ROOT/'no_gap',ROOT])),
                   OMP_NUM_THREADS='2',MKL_NUM_THREADS='2')
        self.proc=subprocess.Popen([str(ROOT.parent/'.env/bin/python'),'-B','-u',str(service)],
             env=env,cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
if __name__=='__main__':
    try:
        loop.Agent=Agent
        loop.main()
        for i in map(int,loop.ARGS):
            path=loop.OUT/f'episode_{i:03}/score.json'
            if not path.exists():continue
            row=read(path)
            row.update(parent_epoch=meta['selected_epoch'],extra_updates=0 if parent else meta['extra_updates'],model='parent' if parent else MODEL)
            write(path,row)
            if row['blocked']:break
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    loop.sim.app.close()
