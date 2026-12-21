"""Local inference only. Input RGB frames have the same crop and resolution as collection."""
from pathlib import Path
import json, time, os, sys, struct, hashlib
import signal
import sigrec
job=Path(__file__).resolve().parent
def terminate(*_):
    raise SystemExit(143)
signal.signal(signal.SIGTERM, terminate)
sigrec.install(job / 'policy.signal')
import numpy as np
import torch, cv2
from lerobot.policies.act.modeling_act import ACTPolicy
from temporal import CHUNK, PROFILE
from terminal import EndHead, predict as predict_chunk
cv2.setNumThreads(1)
torch.set_num_threads(2)
out=Path(os.environ["LOCAL_ACT_OUT"])
ipc=job/'ipc'
clock=time.monotonic
def put(path,obj):
    tmp=path.with_name(path.name+'.tmp')
    tmp.write_text(json.dumps(obj,allow_nan=False))
    tmp.replace(path)
def images(audit=False, after_frames=None):
    src={}
    seq=[];ts=[];receipts=[]
    for name in ('beam','right_wrist'):
        path=ipc/(name+'.rgb')
        raw=path.read_bytes()
        # A fast feedback cycle may still see the previous camera frame.
        # Await its successor inside the same request deadline.
        while after_frames is not None and struct.unpack_from('<Q',raw)[0] <= after_frames[len(seq)]:
            if (ipc/'quit').exists() or (job/'stop.request').exists():
                raise SystemExit(0)
            time.sleep(.0005)
            raw=path.read_bytes()
        if audit:
            (job/('audit_'+name+'.rgb')).write_bytes(raw)
        idx,t,exposure=struct.unpack_from('<Qdd',raw)
        a=np.frombuffer(raw,np.uint8,offset=24).reshape(240,424,3)
        src['observation.images.'+name]=tensor(a)
        seq.append(idx);ts.append(exposure);receipts.append(t)
    return src,seq,ts,receipts
def tensor(rgb):
    frame=cv2.resize(rgb,(256,144),interpolation=cv2.INTER_AREA)
    return torch.from_numpy(frame).permute(2,0,1).unsqueeze(0).cuda().float().div_(255.)

@torch.inference_mode()
def infer(state, batch):
    batch["observation.state"]=torch.tensor([state],device="cuda",dtype=torch.float32)
    windows,features=predict_chunk(p,batch)
    # Same update as ACTPolicy.select_action, sharing its one forward pass
    # with the termination head and retaining the raw window for validation.
    action=p.temporal_ensembler.update(windows)
    remaining=end_head(features)
    raw=windows[0].cpu().numpy()
    if raw.shape!=(CHUNK,7) or not np.isfinite(raw).all():
        raise ValueError("invalid ACT chunk")
    return dict(actions=raw.tolist(),action=action[0].tolist(),remaining=remaining.item())

def predict(state,audit=False,after_frames=None):
    t=clock()
    batch,seq,ts,receipts=images(audit,after_frames)
    result=infer(state,batch)
    now=clock()
    return dict(epoch=109,frames=seq,t=ts,received=receipts,done=now,latency_ms=(now-t)*1e3,**result)

def load_model():
    global p,end_head
    assert hashlib.sha256((out/'pretrained_model/model.safetensors').read_bytes()).hexdigest()=='4ef0468351e3a3943623c219baa9ebc1751fa26d9b388302889665b0a1d30af3'
    p=ACTPolicy.from_pretrained(out/'pretrained_model',strict=True,local_files_only=True).cuda().eval()
    assert list(p.config.image_features)==['observation.images.beam','observation.images.right_wrist']
    if (p.config.chunk_size, p.config.n_action_steps, p.config.temporal_ensemble_coeff)!=(CHUNK,1,.01):
        raise ValueError("unexpected ACT temporal configuration")
    end_head=EndHead.load(job/"end109.safetensors","cuda")

def serve():
    # Initialize the CUDA kernels while the two read-only connections start.
    # Warmup never reads cameras or publishes actions. Its history is discarded.
    for _ in range(31):
        if (ipc/'quit').exists() or (job/'stop.request').exists():
            return
        infer([0.]*7, {name:torch.zeros((1,3,144,256), device="cuda") for name in p.config.image_features})
    p.reset()
    if sys.argv[1:] == ["--preload"]:
        print("ACT warmup complete", time.time(), flush=True)
        while not (ipc/"snapshot.ready").is_file():
            if (ipc/"quit").exists() or (job/"stop.request").exists():
                return
            time.sleep(.01)
        if (ipc/"quit").exists() or (job/"stop.request").exists():
            return
    gap=json.loads((job/'measurement.json').read_text())['gap_mm']
    state=json.loads((job/'snapshot.json').read_text())[0]['q_deg']+[gap]
    r=predict(state)
    a=np.asarray(r['actions'])
    print('RGB latency',round(r['latency_ms'],1),'age ms',np.round((r['done']-np.array(r['t']))*1000,1),'delta',np.round(a[0]-state,4))
    print('chunk deltas',np.round(a[[0,1,5,10,20,30,39]]-state,3))
    put(job/'preview.json',dict(info=r,actions=a.tolist(),state=state))
    if sys.argv[1:] == ['--preview']:
        return
    put(ipc/'ready',dict(pid=os.getpid(),epoch=109,chunk=CHUNK,profile=PROFILE))
    runid, expected = None, 0
    while not (ipc/'quit').exists():
        audit=ipc/'audit.request'
        if audit.exists():
            q=json.loads(audit.read_text())
            audit.unlink()
            # Both exposures must be newer than the independent idle check.
            for name in ('beam','right_wrist'):
                while True:
                    with (ipc/(name+'.rgb')).open('rb') as src:
                        _,receipt,t=struct.unpack('<Qdd',src.read(24))
                    if min(receipt,t)>q['after']:
                        break
                    if clock()-q['after']>3:
                        raise TimeoutError('no new audit frame')
                    time.sleep(.005)
            p.reset()
            runid, expected = None, 0
            r=predict(q['state'],audit=True)
            put(ipc/'audit.response',dict(r,token=q['token']))
            continue
        if not (ipc/'request').exists():
            time.sleep(.0008)
            continue
        q=json.loads((ipc/'request').read_text())
        (ipc/'request').unlink()
        session, index=q["token"].rsplit("-",1)
        if session != runid:
            # The read-only check and the move use different histories.
            p.reset()
            runid, expected=session,0
        if index != str(expected):
            raise ValueError("nonsequential ACT request")
        r=predict(q["state"],after_frames=q["after_frames"])
        expected+=1
        put(ipc/'response',dict(r,token=q['token']))

if __name__ == '__main__':
    try:
        load_model()
        serve()
    except BaseException as e:
        put(ipc/'failed',str(e))
        raise
    finally:
        (ipc/'ready').unlink(missing_ok=True)
