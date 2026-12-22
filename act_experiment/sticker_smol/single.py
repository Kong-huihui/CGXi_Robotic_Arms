"""Isolated, contact-driven right-arm demonstrations. No network or robot SDK."""
from pathlib import Path
import json,sys,os,time,gc,traceback
ROOT=Path(__file__).resolve().parent
MODE=os.environ['SMOL_MODE']
ARGS=os.environ['SMOL_ARGS'].split()
WORK=Path(os.environ['SMOL_WORK'])
os.environ.update(STICKER_MODE='replay',STICKER_ARGS='',STICKER_WORK=str(WORK))
sys.path.insert(0,str(ROOT.parent/'sticker200'))
from scene import sim,carb,np,omni,Placement,PolicyDriver,contacts,observed,phys,UsdGeom,UsdPhysics
from workcell_cameras import CAMERAS
import omni.replicator.core as rep
import omni.physx
from plan import TARGET,GOAL,START
VIEWS=['Overhead','Right wrist']
class Bench:
    def __init__(self,images):
        self.ctx=omni.usd.get_context()
        assert self.ctx.open_stage(str(TARGET))
        stage=self.ctx.get_stage()
        self.stage=stage
        self.timeline=omni.timeline.get_timeline_interface()
        self.timeline.set_end_time(86400.)
        settings=carb.settings.get_settings()
        settings.set_bool('/physics/disableContactProcessing',False)
        settings.set_int('/persistent/physics/numThreads',0)
        sim.configure_timing(stage,self.timeline)
        sim.app.update()
        assert (sim.CONTROL_HZ,sim.PHYSICS_HZ,sim.RENDER_HZ,sim.GRIP_PERCENT)==(20,240,60,20)
        self.place=Placement(stage)
        sticker=stage.GetPrimAtPath('/World/BlueSticker')
        assert abs(UsdGeom.Cylinder(sticker).GetRadiusAttr().Get()-.05)<1e-7
        assert not sticker.HasAPI(UsdPhysics.CollisionAPI)
        self.cams=[]
        if images:
            rep.orchestrator.set_capture_on_play(True)
            for name in VIEWS:
                product=rep.create.render_product(CAMERAS[name],(256,160))
                rgb=rep.AnnotatorRegistry.get_annotator('rgb')
                rgb.attach(product)
                self.cams.append((product,rgb))
            import omni.kit.loop._loop as loop
            runner=loop.acquire_loop_interface()
            runner.set_manual_step_size(.05)
            runner.set_manual_mode(True)
            stage.SetTimeCodesPerSecond(20.)
            stage.SetFramesPerSecond(20.)
            self.timeline.set_time_codes_per_second(20.)
            self.timeline.set_target_framerate(20.)
            settings.set_int('/persistent/simulation/minFrameRate',20)
            sim.app.update()
    def close(self):
        # Timeline stop can already invalidate the render graph. Kit owns its
        # render products and releases them when SimulationApp closes.
        if self.cams:rep.orchestrator.stop()

def centre(poses):
    x,y,z,w=poses[:,3:].T
    axis=np.stack([2*(x*z+w*y),2*(y*z-w*x),1-2*(x*x+y*y)],1)
    return poses[:,:3]+.093*axis

def score(case,pose,final,touch,table,gap,ctrl,d,park):
    xyz=centre(np.vstack([pose,final]).astype(float))
    shift=np.linalg.norm(xyz[0,:2]-[case['x'],case['y']])
    height=xyz[:-1,2]-xyz[0,2]
    held=touch[:,1,:].all(1)
    lifted=np.where(held & (height>.055))[0]
    x,y,z,w=final[3:].astype(float)
    q=np.array([x,y,z])
    corners=park.corners
    bottom=(corners+2*np.cross(q,np.cross(q,corners)+w*corners)+xyz[-1])[:,2].min()
    floor=bool(len(lifted) and table[lifted[-1]+1:].any() and abs(bottom-.8)<.004)
    stable=bool(np.ptp(xyz[-11:],axis=0).max()<.002 and np.ptp(pose[-11:,3:],axis=0).max()<.025)
    release=bool(gap[1]>.14 and not touch[-6:].any())
    error=np.linalg.norm(xyz[-1,:2]-GOAL)
    ok=bool(len(lifted)>=4 and floor and release and stable and error<=.050 and not d.hit and
            not touch[:,0,:].any() and shift<.005 and np.linalg.norm(xyz[0,:2]-START)<=.100 and ctrl.blocked is None)
    return dict(success=ok,held_lift_steps=len(lifted),lift_mm=round(float(height.max()*1000),2),
        center_error_mm=round(float(1000*error),3),start_shift_mm=round(float(shift*1000),3),
        start_center=xyz[0].tolist(),final_center=xyz[-1].tolist(),support=floor,stable=stable,
        release=release,contact_table=int(d.hit),min_clearance_mm=(ctrl.minimum*1000).round(3).tolist(),
        bottom_mm=round(float((bottom-.800)*1000),2),steps=ctrl.control_points,physics_steps=ctrl.physics_steps)
def run(b,index):
    source=ROOT/f'run/plan_{index}.npz'
    with np.load(source) as plan:
        act=plan['actions']
        c=json.loads(str(plan['case']))
    dest=ROOT/'data'/f"episode_{c['id']:03}"
    if dest.exists() and MODE=='collect':return
    tic=time.monotonic()
    print('START',index,c['kind'],c['lean'],len(act),flush=True)
    b.place.edit(c['pose'])
    b.place.commit_for_physics()
    b.timeline.play()
    for _ in range(20):sim.app.update()
    if b.cams:
        while not all(a.get_data().shape==(160,256,4) for _,a in b.cams):
            if time.monotonic()-tic>250:raise RuntimeError('Camera timeout')
            sim.app.update()
            time.sleep(.004)
    else:carb.settings.get_settings().set_bool('/physics/updateToUsd',False)
    ctrl=sim.Controller()
    if np.max(abs(ctrl.actual[1]-act[0,:6]))>.2 or np.max(abs(ctrl.actual[0]))>.2:
        print('BAD INIT',ctrl.actual,act[0])
        raise RuntimeError('Unplanned starting position')
    full=np.column_stack((np.zeros((len(act),6)),np.full(len(act),145.),act))
    try:ctrl.preview_policy(full)
    except Exception as exc:
        ctrl.block(exc)
        raise
    driver=PolicyDriver(ctrl)
    driver.events=None
    driver.events=contacts(driver)
    loop=sim.PhysicsLoop(ctrl)
    loop.pick=driver
    sub=omni.physx.get_physx_interface().subscribe_physics_on_step_events(loop.before_step,pre_step=True,order=0)
    rows=[]
    if b.cams:images=np.empty((len(act),2,160,256,3),dtype=np.uint8)
    try:
        for i,command in enumerate(full):
            state,pose=observed(driver)
            if not np.isfinite(state).all() or np.max(abs(state[:6]))>.25:
                raise ValueError("Unexpected passive arm movement")
            driver.command=command
            if b.cams:
                for k,(_,a) in enumerate(b.cams):images[i,k]=a.get_data()[:,:,:3]
            touch=driver.time-driver.seen<.065
            table=ctrl.physics_steps-driver.table_tick<16
            rows.append((state[7:],pose,touch,table,driver.compression()*1000))
            if b.cams:
                sim.app.update()
                loop.skin.update(driver.compression())
            else:
                for j in range(12):
                    phys.simulate(1./240.,(i*12+j)/240.)
                    phys.fetch_results()
                    if loop.error:raise loop.error
            if loop.error:raise loop.error
            if ctrl.physics_steps!=12*(i+1):raise RuntimeError('Control timing lost')
            np.testing.assert_allclose(ctrl.end[1],command[7:13],atol=1e-6)
        state,pose,touch,table,comp=map(np.stack,zip(*rows))
        final,_,gap=driver.observation()
        m=score(c,pose,final,touch,table,gap,ctrl,driver,b.place)
        print('RESULT',index,m['success'],m['center_error_mm'],m['lift_mm'],m['held_lift_steps'],
               m['support'],m['stable'],m['release'],m['min_clearance_mm'],m['bottom_mm'],round(time.monotonic()-tic,1),flush=True)
        if b.cams and m['success'] and MODE=='collect':
            for view in images.transpose(1,0,2,3,4):
                assert np.ptp(view,axis=(1,2,3)).min()>15 and np.max(np.abs(np.diff(view[::20].astype(float),axis=0)))>10
            tmp=ROOT/'data'/('.pending_'+str(index))
            tmp.mkdir(exist_ok=True)
            np.save(tmp/'rgb.npy',images)
            np.savez_compressed(tmp/'signals.npz',time_s=np.arange(len(act))/20,state=state.astype('f'),action=act.astype('f'),
                pose=pose,touch=touch[:,1,:],table_touch=table,compression_mm=comp,final=final,final_gap=gap[1])
            m.update(c,views=VIEWS,fps=20,physics_hz=240,grip_percent=20,arm='right',source='Isaac Sim',goal=GOAL.tolist(),radius_m=.05)
            (tmp/'episode.json').write_text(json.dumps(m,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
            tmp.rename(dest)
    finally:
        sub=None
        driver.events=None
        loop.pick=loop.ctrl=None
        loop.skin.update(np.zeros(4))
        if not b.cams:carb.settings.get_settings().set_bool('/physics/updateToUsd',True)
        b.timeline.stop()
        for _ in range(5):sim.app.update()
        gc.collect()
def main():
    bench=Bench(MODE!='probe')
    try:
        for arg in ARGS:run(bench,int(arg))
    finally:bench.close()
if __name__=='__main__':
    try:main()
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    sim.app.close()
