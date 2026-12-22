"""Visual ACT in Isaac Sim, without trajectory commands or pose feedback to the policy."""
import os,sys,hashlib,json,subprocess,gc,time,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'sticker200'))
from scene import Factory, PolicyDriver, ARGS, DATA, Case, sim, np, omni, contacts, observed, measure
from playback import Client

class Inference(Client):
    def __init__(self,path):
        keep=('HOME','TMPDIR','XDG_RUNTIME_DIR','XDG_CACHE_HOME','XDG_CONFIG_HOME','XDG_DATA_HOME',
              'TORCH_HOME','HF_HOME','HF_HUB_OFFLINE','HF_HUB_DISABLE_TELEMETRY','PYTHONNOUSERSITE',
              'PYTHONDONTWRITEBYTECODE','OPENBLAS_NUM_THREADS','LANG','OMP_NUM_THREADS','MKL_NUM_THREADS')
        env={k:os.environ[k] for k in keep if k in os.environ}
        env.update(PATH='/usr/bin:/bin',CUDA_VISIBLE_DEVICES='')
        self.proc=subprocess.Popen([str(ROOT.parent/'.env/bin/python'),'-B','-u',str(ROOT/'infer.py'),str(path)],
                    env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,cwd=ROOT)
        if self.proc.stdout.readline()!=b'READY\n':raise RuntimeError('LeRobot worker failed to load')

def assess(c,pose,touch,final,gap,support,hit,corners):
    score=measure(c,pose,touch,final,gap,support,hit,corners)
    # Placement can occur earlier than in the demonstrations. Retain the exact
    # observations and count real worktop contacts since the bimanual transfer.
    x,y,z,w=pose[:,3:].T
    height=pose[:,2]+.093*(1.-2.*(x*x+y*y))
    elevated=height>height[0]+.09
    lifted=bool((elevated & touch[:,0,:].all(1)).any())
    shared=np.flatnonzero(touch.all(axis=(1,2)) & elevated)
    supported=bool(score['handoff'] and len(shared) and support[shared[-1]+1:].any())
    score['support_after_handoff']=supported
    score['original_window_success']=score['success']
    score['success']=bool(lifted and score['handoff'] and score['standing'] and score['stable']
        and score['release'] and supported and score['foot_extent_mm']<=50.
        and score['center_distance_mm']<=50. and score['start_shift_mm']<5 and not hit)
    score['strict_success']=bool(score['success'] and score['foot_extent_mm']<=45.)
    score['lifted']=lifted
    score['inside_last_85']=score.pop('inside')
    score['table_support_last_85']=score.pop('table_support')
    score['feet_inside']=bool(score['foot_extent_mm']<=50 and score['standing'])
    return score
