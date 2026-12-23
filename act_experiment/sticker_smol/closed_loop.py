"""Headless live-image SmolVLA validation. No replay actions, IK targets or robot transport."""
import sys,os,json,gc,traceback,time,subprocess
from pathlib import Path
from single import Bench, score, centre, sim, omni, np, PolicyDriver, observed, contacts, ROOT, ARGS, GOAL
import omni.kit.loop._loop as kitloop

from training_cases import selection, DEST
SPLIT=os.environ.get('SMOL_SPLIT','validation')
IDS=selection(SPLIT)
OUT=DEST if SPLIT=='train' else ROOT/'run/closed_loop'
META=json.loads((ROOT/'run/extension/summary.json').read_text())
DURATION=360
PERIOD=10
HORIZON=50
PARK=np.array([54.003,-7.117,119.334,-109.063,36.599,-92.199])

class Agent:
    def __init__(self):
        keep=('HOME','TMPDIR','XDG_RUNTIME_DIR','XDG_CACHE_HOME','XDG_CONFIG_HOME','XDG_DATA_HOME',
             'TORCH_HOME','HF_HOME','HF_HUB_OFFLINE','HF_HUB_DISABLE_TELEMETRY','PYTHONNOUSERSITE',
             'PYTHONDONTWRITEBYTECODE','OPENBLAS_NUM_THREADS','LANG','OMP_NUM_THREADS','MKL_NUM_THREADS',
             'CUDA_CACHE_PATH','TOKENIZERS_PARALLELISM','TRANSFORMERS_OFFLINE')
        env={k:os.environ[k] for k in keep if k in os.environ}
        env.update(PATH='/usr/bin:/bin',PYTHONPATH=str(ROOT/'packages'))
        self.proc=subprocess.Popen([str(ROOT.parent/'.env/bin/python'),'-B','-u',str(ROOT/'sim_policy.py')],
             env=env,cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    def ready(self):
        if self.proc.stdout.readline().decode().strip()!='READY '+META['best_sha256']:
            raise RuntimeError('Policy failed to restore verified weights')
        print('READY',META['best_epoch'],META['best_sha256'],flush=True)
    def reset(self,task):
        assert '\n' not in task and task.isascii()
        self.proc.stdin.write(b'R'+task.encode()+b'\n')
        self.proc.stdin.flush()
    def predict(self,state,rgb):
        assert state.shape==(7,) and rgb.dtype==np.uint8 and rgb.shape==(2,160,256,3)
        self.proc.stdin.write(b'O'+state.astype('<f4').tobytes()+rgb.tobytes())
        self.proc.stdin.flush()
        data=self.proc.stdout.read(HORIZON*7*4)
        if len(data)!=HORIZON*7*4:raise RuntimeError('Policy pipe terminated')
        return np.frombuffer(data,dtype='<f4').reshape(HORIZON,7).copy()
    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            self.proc.wait()

def read_cameras(b):
    rgb=np.stack([a.get_data()[:,:,:3] for _,a in b.cams])
    if rgb.shape!=(2,160,256,3) or rgb.dtype!=np.uint8 or np.ptp(rgb,axis=(1,2,3)).min()<=15:
        raise ValueError('Camera data missing or invalid')
    return rgb

def record(d):
    state,pose=observed(d)
    if not np.isfinite(state).all() or not np.isfinite(pose).all() or np.max(abs(state[:6]))>.25:
        raise ValueError('Invalid feedback or passive arm movement')
    touch=d.time-d.seen<.065
    table=d.ctrl.physics_steps-d.table_tick<16
    return (state,pose,touch,table,d.observation()[1][1],d.compression()*1000)

def run(b,agent,index):
    dest=OUT/f'episode_{index:03}'
    if dest.exists():raise RuntimeError('Result exists for '+str(index))
    meta=json.loads((ROOT/f'data/episode_{index:03}/episode.json').read_text())
    assert meta['id']==index and meta['split']==SPLIT and index in META[SPLIT+'_ids']
    assert index in IDS and not set(META['train_ids']).intersection(META['validation_ids'])
    task=json.loads((ROOT/'run/CGXi_right_plush_100/prompts.json').read_text())[meta['kind']]['task']
    assert task==meta['task']
    tic=time.monotonic()
    print('START',index,meta['kind'],flush=True)
    b.place.edit(meta['pose'])
    b.place.commit_for_physics()
    b.timeline.play()
    for _ in range(60):sim.app.update()
    while not all(a.get_data().shape==(160,256,4) for _,a in b.cams):
        if time.monotonic()-tic>250:raise RuntimeError('Camera timeout')
        sim.app.update()
        time.sleep(.004)
    ctrl=sim.Controller()
    d=PolicyDriver(ctrl)
    d.events=None
    d.events=contacts(d)
    loop=sim.PhysicsLoop(ctrl)
    loop.pick=d
    sub=omni.physx.get_physx_interface().subscribe_physics_on_step_events(loop.before_step,pre_step=True,order=0)
    rows,images,chunks,commands,buffered,latencies=[],[],[],[],[],[]
    try:
        try:
            if np.max(abs(ctrl.actual[1]-PARK))>.2 or np.max(abs(ctrl.actual[0]))>.2:
                raise RuntimeError('Incorrect initial arm configuration')
            agent.reset(task)
            for i in range(DURATION):
                obs=record(d)
                rgb=read_cameras(b)
                rows.append(obs)
                images.append(rgb)
                if i%PERIOD==0:
                    now=time.monotonic()
                    chunk=agent.predict(obs[0][7:],rgb)
                    latencies.append(time.monotonic()-now)
                    if chunk.shape!=(HORIZON,7) or not np.isfinite(chunk).all():
                        raise ValueError('Invalid action chunk')
                    chunks.append(chunk)
                    full=np.column_stack([np.zeros((HORIZON,6)),np.full(HORIZON,145.),chunk])
                    ctrl.refresh_feedback()
                    ctrl.guard.tracking(ctrl.measured,ctrl.buffered())
                    ctrl.preview_policy(full)
                d.command=full[i%PERIOD]
                commands.append(d.command[7:])
                for _ in range(3):loop.update()
                if ctrl.control_points!=i+1 or ctrl.physics_steps!=12*(i+1):
                    raise RuntimeError('Control timing lost')
                buffered.append(ctrl.buffered())
                if (i+1)%100==0:print('STEP',index,i+1,round(time.monotonic()-tic,2),flush=True)
            ctrl.refresh_feedback()
        except sim.ClearanceError as exc:
            ctrl.block(exc)
            if not rows:raise
        except Exception as exc:
            ctrl.block(exc)
            raise
        state,pose,touch,table,tips,comp=map(np.stack,zip(*rows))
        final,_,gap=d.observation()
        m=score(meta,pose,final,touch,table,gap,ctrl,d,b.place)
        xyz=centre(np.vstack([pose,final]).astype(float))
        held=touch[:,1,:].all(axis=1)
        height=1000*(xyz[:-1,2]-xyz[0,2])
        dist=1000*np.linalg.norm(xyz[:-1,:2]-GOAL,axis=1)
        carried=held & (height>55)
        m.update(id=index,split=SPLIT,kind=meta['kind'],task=task,task_zh=meta['task_zh'],epoch=META['best_epoch'],
            weights=META['best_sha256'],session=ctrl.session,period=PERIOD,horizon=HORIZON,timeout=DURATION,
            control_hz=20,physics_hz=240,render_hz=60,grip_percent=20,blocked=ctrl.blocked,
            both_steps=int(held.sum()),one_or_more_steps=int(touch[:,1,:].any(axis=1).sum()),
            left_contact=bool(touch[:,0,:].any()),peak_held_mm=round(float(height[held].max()),2) if held.any() else None,
            closest_held_mm=round(float(dist[carried].min()),2) if carried.any() else None,
            start_error_mm=round(float(dist[0]),2),min_gap_mm=round(float(state[:,13].min()),2),
            last_gap_mm=round(float(gap[1]*1000),2),queries=len(chunks),time_s=round(time.monotonic()-tic,2),
            inference_ms=round(float(np.mean(latencies))*1000,2),noise='mean of two fixed Gaussian pairs +/-; seed 20261213')
        tmp=OUT/f'.pending_{index:03}'
        tmp.mkdir(exist_ok=True)
        np.save(tmp/'rgb.npy',np.stack(images+[read_cameras(b)]))
        np.savez_compressed(tmp/'rollout.npz',state=state,pose=pose,touch=touch,table=table,tips=tips,
            compression_mm=comp,final=final,gap_m=gap,centres=xyz,raw=np.stack(chunks),target=np.array(commands),
            buffered=np.array(buffered),inference_s=np.array(latencies))
        (tmp/'score.json').write_text(json.dumps(m,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
        tmp.rename(dest)
        print('RESULT',index,m['success'],'err',m['center_error_mm'],'lift',m['lift_mm'],'held',m['held_lift_steps'],
            'both',m['both_steps'],'release',m['release'],'blocked',m['blocked'],'s',m['time_s'],flush=True)
        return not ctrl.blocked
    finally:
        sub=None
        d.events=None
        loop.pick=loop.ctrl=None
        loop.skin.update(np.zeros(4))
        b.timeline.stop()
        for _ in range(5):sim.app.update()
        gc.collect()

def main():
    ids=list(map(int,ARGS)) if ARGS else IDS
    assert len(set(ids))==len(ids) and set(ids)<=set(IDS) and META['best_epoch']==12
    agent=Agent()
    b=None
    try:
        b=Bench(True)
        runner=kitloop.acquire_loop_interface()
        runner.set_manual_step_size(1/60.)
        b.stage.SetTimeCodesPerSecond(60.)
        b.stage.SetFramesPerSecond(60.)
        sim.configure_timing(b.stage,b.timeline)
        sim.app.update()
        agent.ready()
        for idx in ids:
            if not run(b,agent,idx):
                print('STOP_ON_BLOCK',idx,flush=True)
                break
    finally:
        agent.close()
        if b:b.close()
if __name__=='__main__':
    try:main()
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    sim.app.close()
