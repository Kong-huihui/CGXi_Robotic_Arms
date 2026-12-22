"""Live SmolVLA roll-in, then a pre-contact takeover by the calibrated IK teacher."""
import gc,os,sys,time,traceback
from design import ROOT,EXP,CFG,STARTS,read,write
from no_gap.simrun import loop, JointAgent
from single import VIEWS
import plan
import numpy as np
sim=loop.sim
OUT=EXP/'cases'

def both(right):
    return np.column_stack((np.zeros((len(right),6)),np.full(len(right),145.),right))

def preview(ctrl,points):
    if not np.isfinite(points).all():raise ValueError('Invalid action')
    ctrl.refresh_feedback()
    ctrl.guard.tracking(ctrl.measured,ctrl.buffered())
    ctrl.preview_policy(points)

def correct(ctrl,obs,c,w,other,t):
    # The pending target must be consumed before any replacement reaches the drives.
    state,pose=obs[:2]
    centre=loop.centre(pose[None])[0]
    delta=centre[:2]-np.array([c['x'],c['y']])
    if np.linalg.norm(delta)>.002:raise ValueError('Object moved before pre-contact takeover')
    current=state[7:].copy()
    start=ctrl.buffered()[1].copy()
    start[6]*=1000
    target=dict(c,x=float(centre[0]),y=float(centre[1]))
    expert=plan.teacher(w,target,c['lean'])
    assert expert.shape==(301,7)
    join=56
    goal=expert[join]
    # Reopen while moving to an approach point above the object. Account for
    # measured and already-buffered motion when choosing the bridge duration.
    dev=np.maximum(abs(goal-current),abs(goal-start))
    n=max(12,int(np.ceil(1.6*max(dev[:6].max()/1.65,dev[6]/6.))))
    u=np.arange(1,n+1)[:,None]/n
    bridge=start+(goal-start)*u*u*(3.-2.*u)
    suffix=np.vstack([bridge,expert[join+1:]])
    path=np.vstack([start,suffix])
    assert np.max(abs(np.diff(path[:,:6],axis=0)))<1.81
    plan.check(w,(ctrl.guard,other),path)
    full=both(suffix)
    preview(ctrl,full)
    ref=expert[t]
    info=dict(takeover=t,join=join,bridge=n,shift_xy_mm=(1000*delta).tolist(),
        observed=current.tolist(),pending=start.tolist(),joint_mae_at_takeover=float(np.mean(abs(ref[:6]-current[:6]))),
        gap_at_takeover_mm=float(current[-1]),ik_target_xy=centre[:2].tolist())
    return full,info

def run(b,agent,i,w,other):
    folder=OUT/f'episode_{i:03}'
    assert not folder.exists()
    c=read(ROOT/f'data/episode_{i:03}/episode.json')
    assert c['id']==i and c['split']=='train' and i in STARTS and c['success']
    cut,sign=STARTS[i]
    tic=time.monotonic()
    print('START',i,cut,sign,flush=True)
    b.place.edit(c['pose'])
    b.place.commit_for_physics()
    b.timeline.play()
    for _ in range(60):sim.app.update()
    while not all(a.get_data().shape==(160,256,4) for _,a in b.cams):
        if time.monotonic()-tic>250:raise RuntimeError('Camera timeout')
        sim.app.update()
    ctrl=sim.Controller()
    d=loop.PolicyDriver(ctrl)
    d.events=None
    d.events=loop.contacts(d)
    engine=sim.PhysicsLoop(ctrl)
    engine.pick=d
    sub=loop.omni.physx.get_physx_interface().subscribe_physics_on_step_events(engine.before_step,pre_step=True,order=0)
    images,rows,cmds,chunks=[],[],[],[]
    try:
        if np.max(abs(ctrl.actual[1]-loop.PARK))>.2 or np.max(abs(ctrl.actual[0]))>.2:
            raise ValueError('Initial joints outside expected park')
        agent.reset(c['task'])
        t=0
        while True:
            obs=loop.record(d)
            rgb=loop.read_cameras(b)
            if t<=cut and (obs[2].any() or d.hit):raise ValueError('Contact before takeover')
            if t<cut:
                if t%10==0:
                    chunk=agent.predict(obs[0][7:],rgb)
                    assert chunk.shape==(50,7)
                    chunks.append(chunk.copy())
                    if sign and t==cut-10:
                        ramp=np.minimum(np.arange(1,51)/10.,1.)
                        chunk[:,0]+=sign*1.5*ramp*ramp*(3-2*ramp)
                    act=both(chunk)
                    preview(ctrl,act)
                command=act[t%10]
            else:
                if t==cut:
                    suffix,info=correct(ctrl,obs,c,w,other,t)
                    print('TAKEOVER',i,'mae',round(info['joint_mae_at_takeover'],3),'gap',round(info['gap_at_takeover_mm'],2),flush=True)
                command=suffix[t-cut]
            d.command=command
            rows.append(obs)
            images.append(rgb)
            cmds.append(command[7:])
            for _ in range(3):engine.update()
            t+=1
            if ctrl.control_points!=t or ctrl.physics_steps!=12*t:raise RuntimeError('Control timing lost')
            if t>cut:
                np.testing.assert_allclose(ctrl.end[1],command[7:13],atol=1e-5,rtol=0.)
                if t==cut+len(suffix):break
        ctrl.refresh_feedback()
        state,pose,touch,table,tips,comp=map(np.stack,zip(*rows))
        final,_,gap=d.observation()
        m=loop.score(c,pose,final,touch,table,gap,ctrl,d,b.place)
        if touch[:,0].any() or d.hit:raise RuntimeError('Unexpected left or table contact')
        m.update(info,id=i,kind=c['kind'],task=c['task'],task_zh=c['task_zh'],split='train',
             policy=CFG['selected_sha256'],perturb_deg=sign*1.5,session=ctrl.session,teacher='IK before contact',
             control_hz=20,physics_hz=240,render_hz=60,grip_percent=20,views=VIEWS,supervised_steps=t-cut)
        tmp=OUT/f'.pending_{i:03}'
        tmp.mkdir()
        # Keep full provenance. Train only on the suffix starting at the takeover observation.
        np.save(tmp/'rgb.npy',np.stack(images))
        np.savez_compressed(tmp/'signals.npz',time_s=np.arange(t)/20,state=state[:,7:].astype('f'),action=np.array(cmds,dtype='f'),
            pose=pose,touch=touch[:,1],table_touch=table,compression_mm=comp,final=final,final_gap=gap[1],
            policy_chunks=np.array(chunks),expert_mask=np.arange(t)>=cut)
        write(tmp/'episode.json',m)
        tmp.rename(folder)
        print('RESULT',i,m['success'],m['center_error_mm'],m['lift_mm'],m['min_clearance_mm'],round(time.monotonic()-tic,1),flush=True)
    except Exception as e:
        ctrl.block(e)
        print('STOP_ON_BLOCK',i,str(e)[:200],flush=True)
        raise
    finally:
        sub=None
        d.events=None
        engine.pick=engine.ctrl=None
        engine.skin.update(np.zeros(4))
        b.timeline.stop()
        for _ in range(5):sim.app.update()
        gc.collect()

def main():
    ids=list(map(int,loop.ARGS))
    assert ids and len(ids)==len(set(ids)) and set(ids)<=set(STARTS)
    assert all(not (OUT/f'episode_{i:03}').exists() for i in ids)
    agent=JointAgent()
    b=None
    try:
        b=loop.Bench(True)
        runner=loop.kitloop.acquire_loop_interface()
        runner.set_manual_step_size(1/60.)
        b.stage.SetTimeCodesPerSecond(60.)
        b.stage.SetFramesPerSecond(60.)
        sim.configure_timing(b.stage,b.timeline)
        sim.app.update()
        agent.ready()
        stage=plan.Usd.Stage.Open(str(plan.SCENE))
        w,other=plan.right_models(stage,plan.DH)
        for i in ids:run(b,agent,i,w,other)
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
