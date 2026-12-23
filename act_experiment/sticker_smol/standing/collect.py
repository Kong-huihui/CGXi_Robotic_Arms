"""Independent controlled approach errors in the same calibrated bench."""
import gc,os,sys,time,traceback
from design import ROOT,EXP,STARTS,case,write
import closed_loop as loop
from single import VIEWS
import plan,standing_paths as paths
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

def certify(ctrl,other,w,points):
    p=ctrl.buffered()[1].copy()
    p[6]*=1000
    path=np.vstack((p,points))
    if not np.isfinite(path).all() or np.max(abs(np.diff(path[:,:6],axis=0)))>1.81:
        raise ValueError('Invalid segment')
    plan.check(w,(ctrl.guard,other),path)
    full=both(points)
    preview(ctrl,full)
    return full

def run(b,i,w,other):
    folder=OUT/f'episode_{i:03}'
    assert not folder.exists()
    c,spec=case(i)
    prefix=paths.approach(w,c,spec)
    cut=len(prefix)
    tic=time.monotonic()
    print('START',i,spec['scenario'],spec['source_id'],cut,flush=True)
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
    images,rows,cmds=[],[],[]
    try:
        if np.max(abs(ctrl.actual[1]-loop.PARK))>.2 or np.max(abs(ctrl.actual[0]))>.2:
            raise ValueError('Initial joints outside expected park')
        act=certify(ctrl,other,w,prefix)
        t=0
        while True:
            obs=loop.record(d)
            rgb=loop.read_cameras(b)
            if t<=cut and (obs[2].any() or d.hit):raise ValueError('Contact before takeover')
            if t<cut:
                command=act[t]
            else:
                if t==cut:
                    correction,info=paths.recover(w,c,spec,ctrl,obs)
                    suffix=certify(ctrl,other,w,correction)
                    print('TAKEOVER',i,np.round(info['actual_offset_mm'],2),round(info['gap_at_takeover'],2),flush=True)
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
        m.update(spec)
        m.update(info,takeover=cut,kind=c['kind'],task=c['task'],task_zh=c['task_zh'],split='train',
             prefix='controlled IK disturbance',session=ctrl.session,teacher='IK before contact',
             control_hz=20,physics_hz=240,render_hz=60,grip_percent=20,views=VIEWS,supervised_steps=t-cut)
        tmp=OUT/f'.pending_{i:03}'
        tmp.mkdir()
        # Keep full provenance. Train only on the suffix starting at the takeover observation.
        np.save(tmp/'rgb.npy',np.stack(images))
        np.savez_compressed(tmp/'signals.npz',time_s=np.arange(t)/20,state=state[:,7:].astype('f'),action=np.array(cmds,dtype='f'),
            pose=pose,touch=touch[:,1],table_touch=table,compression_mm=comp,final=final,final_gap=gap[1],
            tips=tips,expert_mask=np.arange(t)>=cut)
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

    b=None
    try:
        b=loop.Bench(True)
        runner=loop.kitloop.acquire_loop_interface()
        runner.set_manual_step_size(1/60.)
        b.stage.SetTimeCodesPerSecond(60.)
        b.stage.SetFramesPerSecond(60.)
        sim.configure_timing(b.stage,b.timeline)
        sim.app.update()
        stage=plan.Usd.Stage.Open(str(plan.SCENE))
        w,other=plan.right_models(stage,plan.DH)
        for i in ids:run(b,i,w,other)
    finally:
        if b:b.close()

if __name__=='__main__':
    try:main()
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    sim.app.close()
