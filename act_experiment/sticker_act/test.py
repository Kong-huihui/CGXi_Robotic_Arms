"""Visual ACT in Isaac Sim, without trajectory commands or pose feedback to the policy."""
import os,sys,hashlib,json,subprocess,gc,time,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'sticker200'))
from scene import Factory, PolicyDriver, ARGS, DATA, Case, sim, np, omni, contacts, observed, measure
from playback import Client

from bridge import Inference,assess

def run_one(f,c,client,folder):
    start=time.monotonic()
    f.place.edit(c.pose())
    f.place.commit_for_physics()
    f.tl.play()
    for _ in range(16):sim.app.update()
    timeout=time.monotonic()+120
    while time.monotonic()<timeout:
        if all(a.get_data().shape[:2]==(160,256) for a in f.cams.rgb):break
        sim.app.update()
        time.sleep(.002)
    else:raise RuntimeError('camera not ready')
    ctrl=sim.Controller()
    d=PolicyDriver(ctrl)
    d.events=None
    d.events=contacts(d)
    loop=sim.PhysicsLoop(ctrl)
    loop.pick=d
    sub=omni.physx.get_physx_interface().subscribe_physics_on_step_events(loop.before_step,pre_step=True,order=0)
    rows=[]
    snapshots=[]
    client.proc.stdin.write(b'R')
    try:
        # Same time budget for every start. Never infer a stopping time from a demonstration.
        for i in range(720):
            state,obj=observed(d)
            rgb=f.cams.read()
            if i%20==0:snapshots.append(rgb.copy())
            d.command=client.predict(state,rgb)
            touch=d.time-d.seen<.065
            support=ctrl.physics_steps-d.table_tick<16
            sim.app.update()
            if loop.error:raise loop.error
            if ctrl.physics_steps!=12*(i+1):raise RuntimeError('unsynchronized physics')
            loop.skin.update(d.compression())
            action=np.column_stack((ctrl.end,[p[1]*1000 for p in ctrl.gap_segments])).flatten()
            rows.append((state,action,obj,touch,support,d.command.copy()))
        state,action,pose,touch,support,raw=map(np.stack,zip(*rows))
        final,_,gap=d.observation()
        score=assess(c,pose,touch,final,gap,support,d.hit,f.place.corners)
        score.update(episode=c.idx,kind=c.kind,seconds=round(time.monotonic()-start,1))
        np.savez_compressed(folder/'rollout.npz',state=state,applied=action,predicted=raw,pose=pose,
              final=final,gap=gap,touch=touch,table_touch=support,images_1hz=np.stack(snapshots))
        return score
    finally:
        sub=None
        d.events=None
        loop.pick=loop.ctrl=None
        loop.skin.update(np.zeros(4))
        f.tl.stop()
        for _ in range(4):sim.app.update()
        gc.collect()

def main():
    epoch=int(ARGS[0])
    path=ROOT/'run'/f'epoch_{epoch:02d}'
    if epoch==1:
        path=ROOT/'work/offline/smoke/epoch_01'
    fingerprint=hashlib.sha256((path/'pretrained_model/model.safetensors').read_bytes()).hexdigest()
    assert fingerprint in (path/'weights.sha256').read_text()
    valid=json.loads((ROOT/'run/settings.json').read_text())['validation_ids']
    ids=list(map(int,ARGS[1:])) or valid
    assert set(ids)<=set(valid)
    client=Inference(path/'pretrained_model')
    f=Factory(rgb=True)
    try:
        for i in ids:
            base=path if epoch!=1 else ROOT/'run/smoke'
            folder=base/'simulation'/f'episode_{i:03d}'
            folder.mkdir(exist_ok=True,parents=True)
            dest=folder/'score.json'
            if dest.exists() and json.loads(dest.read_text())['model_sha256']==fingerprint:continue
            info=json.loads((DATA/f'episode_{i:03d}'/'episode.json').read_text())
            assert info['split']=='validation'
            c=Case(**info['case'])
            print('TESTING',epoch,i,c.kind,flush=True)
            score=run_one(f,c,client,folder)
            score['model_sha256']=fingerprint
            tmp=dest.with_suffix('.tmp')
            tmp.write_text(json.dumps(score,indent=2,allow_nan=False)+'\n')
            tmp.replace(dest)
            print('SCORE',epoch,i,score['kind'],score['lifted'],score['handoff'],score['success'],
                  score['center_distance_mm'],score['seconds'],flush=True)
    finally:
        f.close()
        client.close()
    print("SIM_COMPLETE",epoch,flush=True)

if __name__=='__main__':
    try:main()
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    sim.app.close()
