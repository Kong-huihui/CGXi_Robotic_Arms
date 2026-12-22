"""C6 job IPC proxy. The arm and camera clocks stay on the workstation."""
import json, os, time, signal, struct, sys
from pathlib import Path
import cv2
import numpy as np
from client import Client
import sigrec
from temporal import CHUNK,PROFILE

job=Path(__file__).resolve().parent
ipc=job/'ipc'
clock=time.monotonic
cv2.setNumThreads(1)
def check_scene(imgs):
    # An additional rejection criterion only. Never infer correct placement from brightness.
    if not job.name.startswith('shadow5g.'):
        req=json.loads((job/'request.json').read_text())
        if req.get('mode') not in ('move','check') or req.get('backend')!='cgxi_5g':
            raise ValueError("unexpected job mode")
        for name,frame in zip(('beam','right_wrist'),imgs):
            mean=float(frame.mean())
            if not 30<=mean<=225:
                raise ValueError(f'{name} brightness out of range: {mean:.1f}')

def stop(*_):
    raise SystemExit(0)

def cancelled():
    if (ipc/'quit').exists() or (job/'stop.request').exists():stop()
    if (ipc/'camera.failed').exists():raise RuntimeError('camera failed')

def publish(path,obj):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj,allow_nan=False))
    tmp.replace(path)

def images(after):
    seq,ts,receipts,imgs=[],[],[],[]
    start=clock()
    for i,name in enumerate(('beam','right_wrist')):
        while True:
            cancelled()
            raw=(ipc/(name+'.rgb')).read_bytes()
            index,received,exposure=struct.unpack_from('<Qdd',raw)
            now=clock()
            if index>after[i] and 0<=now-received<.15 and 0<=now-exposure<.15:break
            if now-start>=.1:raise TimeoutError('stale camera')
            time.sleep(.0005)
        imgs.append(np.frombuffer(raw,np.uint8,offset=24).reshape(240,424,3))
        seq.append(index)
        ts.append(exposure)
        receipts.append(received)
    return seq,ts,receipts,imgs

def query(client,state,after):
    ids,t,received,imgs=images(after)
    check_scene(imgs)
    reply=client.predict(state,*imgs)
    done=clock()
    if done-min(t+received)>=.15:
        raise TimeoutError(f"stale RGB at {1000*(done-min(t+received)):.2f} ms, pair {reply['image_bytes']} B, network and model {reply['rtt_ms']:.2f} ms")
    cancelled()
    return dict(**reply,frames=ids,t=t,received=received,done=done)

def serve(c):
    # Cold connect and scene priming never enter the motion loop.
    while not (ipc/'snapshot.ready').is_file():
        cancelled()
        time.sleep(.005)
    state=json.loads((job/'snapshot.json').read_text())[0]['q_deg']+[
        json.loads((job/'measurement.json').read_text())['gap_mm']]
    end=clock()+7
    while not all((ipc/(name+'.rgb')).is_file() for name in ('beam','right_wrist')):
        cancelled()
        if clock()>end:raise TimeoutError('missing camera at startup')
        time.sleep(.01)
    # Prime the video stream using the real scene, then reset temporal history.
    ids=[-1,-1]
    for _ in range(6):
        ids,_,_,frames=images(ids)
        check_scene(frames)
        warmup=c.predict(state,*frames)
        print("scene warmup",warmup['total_ms'],warmup['image_bytes'],flush=True)
    c.reset()
    r=query(c,state,ids)
    publish(job/'preview.json',dict(info=r,actions=r['actions'],state=state))
    publish(ipc/'ready',dict(pid=os.getpid(),epoch=109,chunk=CHUNK,profile=PROFILE,backend='5g',
                              local=c.bind,dev=c.dev,peer=c.peer,codec=c.codec,crf=c.crf))
    session,expected=None,0
    req=ipc/'request'
    while True:
        cancelled()
        if not req.is_file():
            time.sleep(.0005)
            continue
        q=json.loads(req.read_text())
        req.unlink()
        run,step=q['token'].rsplit('-',1)
        if session!=run:
            c.reset()
            session,expected=run,0
        if str(expected)!=step:raise ValueError('nonsequential request')
        r=query(c,q['state'],q['after_frames'])
        expected+=1
        publish(ipc/'response',dict(**r,token=q['token']))

def main():
    if sys.argv[1:]!=['--preload']:raise SystemExit('Use the 5G job launcher')
    signal.signal(signal.SIGTERM,stop)
    sigrec.install(job/'policy.signal')
    os.environ['CGXI_CODEC']='h264rgb'
    os.environ['CGXI_CRF']='20'
    if job.name.startswith('shadow5g.'):
        os.environ['CGXI_CRF']=os.environ.get('CGXI_SHADOW_CRF','20')
    try:
        with Client() as c:
            print('C6 ACT-109',c.dev,c.bind,c.peer,c.codec,c.crf,flush=True)
            serve(c)
    except Exception as exc:
        publish(ipc/'failed',str(exc))
        raise
    finally:
        (ipc/'ready').unlink(missing_ok=True)

if __name__=='__main__':main()
