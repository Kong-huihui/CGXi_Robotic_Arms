from pathlib import Path
import os,sys,time,traceback,gc,json,shutil
from dataclasses import asdict
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/"live_act"))
from live import sim,carb,np,omni,TOY,LINKS,Placement,PolicyDriver,Cameras,observed
from pxr import Usd,UsdGeom,UsdPhysics,PhysicsSchemaTools,Sdf,Gf
import omni.physx
from task import Case,KINDS,GOAL,ORIGIN,TARGET_RADIUS,INSTRUCTION,trajectory,candidate,split
from metrics import measure,tracking
import fcntl
import sticker
MODE=os.environ["STICKER_MODE"]
ARGS=os.environ["STICKER_ARGS"].split()
WORK=Path(os.environ["STICKER_WORK"])
DATA=ROOT/"data"
RESULTS=ROOT/"results"
phys=omni.physx.get_physx_simulation_interface()

def contacts(driver):
    paths={driver.ctrl.arms[j].view.link_paths[0][idx]:(j,k)
           for j in range(2) for k,idx in enumerate(driver.pads[j])}
    parts={TOY,*LINKS}
    driver.table_tick=-100
    driver.table_touch=0
    driver.hit=0
    memo={}
    def path(k):
        if k not in memo: memo[k]=str(PhysicsSchemaTools.intToSdfPath(k))
        return memo[k]
    def receive(headers,data):
        for h in headers:
            if not h.num_contact_data: continue
            actors=[path(h.actor0),path(h.actor1)]
            for i in range(2):
                a,b=actors[i],actors[1-i]
                collider=path(h.collider1 if i==0 else h.collider0)
                if b.startswith(sticker.WORKTOP) or collider.startswith(sticker.WORKTOP):
                    if a in parts:
                        driver.table_tick=driver.ctrl.physics_steps
                        driver.table_touch+=1
                    elif a in paths: driver.hit+=1
                if a not in paths or b not in parts: continue
                j,k=paths[a]
                lo=h.contact_data_offset
                impulse=sum((np.asarray(data[n].impulse) for n in range(lo,lo+h.num_contact_data)),np.zeros(3))
                driver.impulses[j,k]+=impulse
                if np.linalg.norm(impulse)>.1*driver.ctrl.physics_dt:
                    driver.seen[j,k]=driver.time
                    driver.counts[j,k]+=1
    return phys.subscribe_contact_report_events(receive)

class Teacher(PolicyDriver):
    def __init__(self,ctrl,plan):
        super().__init__(ctrl)
        self.events=None
        self.events=contacts(self)
        self.plan=plan
    def control_point(self):
        i=self.ctrl.control_points
        self.ctrl.goal[:]=self.plan[0][i]
        return self.plan[1][i]


def recorded(i):
    folder=DATA/f"episode_{i:03d}"
    meta=json.loads((folder/"episode.json").read_text())
    with np.load(folder/"signals.npz") as data:
        q=data["action"].astype(float).reshape(-1,2,7)
        return Case(**meta["case"]),(q[:,:,:6],q[:,:,6]*.001,data["phase"])

class Factory:
    def __init__(self,rgb=False):
        self.ctx=sim.omni.usd.get_context()
        playback=MODE in ("movie","live","replay")
        assert self.ctx.open_stage(str(RESULTS/"CGXi_Sticker.usda" if playback else sim.SCENE))
        self.s=self.ctx.get_stage()
        if not playback: sticker.create(self.s)
        prim=self.s.GetPrimAtPath(sticker.PATH)
        assert prim and not prim.HasAPI(UsdPhysics.CollisionAPI)
        assert abs(UsdGeom.Cylinder(prim).GetRadiusAttr().Get()-TARGET_RADIUS)<1.e-8
        assert self.s.GetPrimAtPath(sticker.WORKTOP+"/Collision").HasAPI(UsdPhysics.CollisionAPI)
        self.tl=sim.omni.timeline.get_timeline_interface()
        self.tl.set_end_time(86400.)
        carb.settings.get_settings().set_bool("/physics/disableContactProcessing",False)
        carb.settings.get_settings().set_int("/persistent/physics/numThreads",0)
        sim.configure_timing(self.s,self.tl)
        sim.app.update()
        assert (sim.CONTROL_HZ,sim.PHYSICS_HZ,sim.RENDER_HZ,sim.GRIP_PERCENT)==(20,240,60,20)
        self.place=Placement(self.s)
        self.cams=Cameras() if rgb else None
        if rgb:
            import omni.kit.loop._loop as omni_loop
            runner=omni_loop.acquire_loop_interface()
            runner.set_manual_step_size(.05)
            runner.set_manual_mode(True)
            self.s.SetTimeCodesPerSecond(20.)
            self.s.SetFramesPerSecond(20.)
            self.tl.set_time_codes_per_second(20.)
            self.tl.set_target_framerate(20.)
            carb.settings.get_settings().set_int("/persistent/simulation/minFrameRate",20)
            sim.app.update()
            print("RATES",self.tl.get_time_codes_per_seconds() if hasattr(self.tl,"get_time_codes_per_seconds") else self.s.GetTimeCodesPerSecond(),self.tl.get_target_framerate())
        self.speed=0
    def run(self,c,save=False,plan=None,video=None):
        if plan is None: plan=trajectory(c)
        self.place.edit(c.pose())
        self.place.commit_for_physics()
        self.tl.play()
        for _ in range(16): sim.app.update()
        if self.cams:
            for i in range(10000):
                if all(a.get_data().shape[:2]==(160,256) for a in self.cams.rgb): break
                sim.app.update()
            else: raise RuntimeError("No RGB from camera")
        if not self.cams: carb.settings.get_settings().set_bool("/physics/updateToUsd",False)
        print("TIMING",self.s.GetTimeCodesPerSecond(),self.tl.get_target_framerate(),self.tl.get_time_codes_per_second(),carb.settings.get_settings().get("/persistent/simulation/minFrameRate"))
        ctrl=sim.Controller()
        d=Teacher(ctrl,plan)
        loop=sim.PhysicsLoop(ctrl)
        loop.pick=d
        sub=omni.physx.get_physx_interface().subscribe_physics_on_step_events(loop.before_step,pre_step=True,order=0)
        folder=DATA/(".partial_"+WORK.name) if MODE=="collect" else WORK/"record"
        folder.mkdir(exist_ok=True)
        start=time.monotonic()
        rows=[]
        if self.cams and save:
            frames=np.lib.format.open_memmap(folder/"rgb.npy",mode="w+",dtype=np.uint8,shape=(len(plan[0]),3,160,256,3))
        try:
            for i in range(len(plan[0])):
                state,obj=observed(d)
                if video: video.capture()
                if self.cams and save: frames[i]=self.cams.read()
                touch=d.time-d.seen<.065
                support=ctrl.physics_steps-d.table_tick<16
                compression=d.compression()*1000
                force=np.linalg.norm(d.impulses,axis=2).flatten()/ctrl.physics_dt
                if self.cams:
                    sim.app.update()
                    if i==0: print("FIRST",ctrl.physics_steps)
                    while ctrl.physics_steps<12*(i+1) and not loop.error:
                        sim.app.update()
                    loop.skin.update(d.compression())
                else:
                    for j in range(12):
                        phys.simulate(1./240.,(i*12+j)/240.)
                        phys.fetch_results()
                if loop.error: raise loop.error
                assert ctrl.physics_steps==12*(i+1),(i,ctrl.physics_steps)
                action=np.column_stack((ctrl.end,[p[1]*1000 for p in ctrl.gap_segments])).flatten()
                rows.append((state,action,obj,touch,compression,force,support))
                if i%120==0 and MODE in ("probe","sample"):
                    print("STEP",i, obj.round(3),state[[6,13]].round(2),touch.flatten().astype(int),d.table_touch,round(time.monotonic()-start,2))
            state,action,pose,touch,comp,force,support=map(np.stack,zip(*rows))
            final,_,gap=d.observation()
            score=measure(c,pose,touch,final,gap,support,d.hit,self.place.corners)
            score.update(tracking(state.astype("f"),action.astype("f")))
            score["success"]=score["success"] and score["smooth"]
            if MODE=="collect" and score["foot_extent_mm"]>45.:
                score["success"]=False
            print("RESULT",c,score,"time",round(time.monotonic()-start,2),flush=True)
            if self.cams and save:
                frames.flush()
                for view in range(3):
                    test=frames[::30,view].astype(np.float32)
                    assert test.std()>5 and np.abs(np.diff(test,axis=0)).mean((1,2,3)).max()>1
                contrast=frames.max(axis=(2,3,4)).astype(int)-frames.min(axis=(2,3,4))
                if (contrast<=10).any():
                    print("DARK",c, (contrast<=10).sum(axis=0),flush=True)
                    score["success"]=False
                del frames
                if MODE=="collect" and score["success"]:
                    assert ctrl.control_points==len(plan[0])
                    assert np.isfinite(np.hstack([state,action,pose,comp,force])).all()
                    np.savez(folder/"signals.npz",time_s=np.arange(len(state))/20,
                             state=state.astype("f"),action=action.astype("f"),phase=plan[2],
                             pose=pose,compression_mm=comp.astype("f"),force_N=force.astype("f"),
                             touch=touch,table_touch=support,final=final,final_gap=gap)
                    meta=dict(case=asdict(c),pose_mm_deg=c.pose(),split=split(c.idx),
                              instruction=INSTRUCTION,goal=GOAL,goal_type="standing_on_sticker",
                              fps=20,physics_hz=240,grip_percent=20,
                              cameras=["Overhead","Left wrist","Right wrist"],contacts=d.counts.tolist(),
                              **score)
                    (folder/"episode.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n")
                    folder.rename(DATA/f"episode_{c.idx:03d}")
            return score
        finally:
            sub=None
            d.events=None
            loop.pick=loop.ctrl=None
            loop.skin.update(np.zeros(4))
            if not self.cams: carb.settings.get_settings().set_bool("/physics/updateToUsd",True)
            self.tl.stop()
            for _ in range(4): sim.app.update()
            gc.collect()
    def close(self):
        if self.cams:self.cams.close()

def export_scene():
    # Compose only after authoring. A live source stage can already contain the in-memory sticker.
    stage=Usd.Stage.CreateInMemory()
    layer=stage.GetRootLayer()
    UsdGeom.SetStageUpAxis(stage,UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage,1.)
    stage.SetDefaultPrim(UsdGeom.Xform.Define(stage,"/World").GetPrim())
    sticker.create(stage)
    # The USD opens at the centre of the sampling disc. Translate all spring links together.
    source=Usd.Stage.Open(str(sim.SCENE))
    foot=source.GetPrimAtPath(TOY).GetAttribute("xformOp:translate").Get()
    offset=Gf.Vec3d(ORIGIN[0]-foot[0],ORIGIN[1]-foot[1],0.)
    for path in [TOY,*LINKS]:
        initial=source.GetPrimAtPath(path).GetAttribute("xformOp:translate").Get()
        node=stage.OverridePrim(path)
        node.CreateAttribute("xformOp:translate",Sdf.ValueTypeNames.Double3).Set(initial+offset)
    assert layer.GetPrimAtPath(sticker.PATH)
    output=Sdf.Layer.CreateAnonymous()
    output.TransferContent(layer)
    output.subLayerPaths=[os.path.relpath(sim.SCENE,RESULTS)]
    out=RESULTS/"CGXi_Sticker.usda"
    assert output.Export(str(out))
    check=Usd.Stage.Open(str(out))
    assert check.GetPrimAtPath(TOY) and check.GetPrimAtPath(sticker.PATH)
    assert np.allclose(check.GetPrimAtPath(TOY).GetAttribute("xformOp:translate").Get()[:2],ORIGIN)

def main():
    if MODE=="export" or (MODE=="collect" and not (RESULTS/"CGXi_Sticker.usda").exists()):
        export_scene()
        if MODE=="export": return
    f=Factory(MODE in ("collect","sample","movie"))
    try:
        if MODE=="collect":
            if WORK.name=="main" or not (RESULTS/"corners.npy").exists():
                tmp=WORK/"corners.npy"
                np.save(tmp,f.place.corners)
                dest=RESULTS/(WORK.name+".npy")
                shutil.copyfile(tmp,dest)
                dest.replace(RESULTS/"corners.npy")
            claims=DATA/".claims"
            claims.mkdir(exist_ok=True)
            for i in range(*map(int,ARGS or ["0","200"])):
                assert 0<=i<200
                if (DATA/f"episode_{i:03d}").exists(): continue
                with (claims/f"{i:03d}").open("a+") as claim:
                    try: fcntl.flock(claim,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError: continue
                    if (DATA/f"episode_{i:03d}").exists(): continue
                    claim.seek(0)
                    first=max([-1,*map(int,claim.read().split())])+1
                    for t in range(first,64):
                        if (WORK/"STOP").exists():return
                        c=candidate(i,t)
                        if c is None: continue
                        try: plan=trajectory(c)
                        except ValueError: continue
                        print("RUN",c,flush=True)
                        if f.run(c,True,plan=plan)["success"]: break
                        print(t,file=claim,flush=True)
                    else: print("EXHAUSTED",i)
        elif MODE=="movie":
            from playback import Recording
            for i in map(int,ARGS or ["8"]):
                c,plan=recorded(i)
                out=RESULTS/f"replay_{i:03d}"
                recorder=Recording(f.s,out)
                try: score=f.run(c,plan=plan,video=recorder)
                finally:
                    recorder.close()
                    with Usd.EditContext(f.s,f.s.GetSessionLayer()):
                        f.s.RemovePrim("/World/ACT_Observer")
                    for _ in range(3): sim.app.update()
                (out/"score.json").write_text(json.dumps(score,indent=2)+"\n")
                assert score["success"],score
        elif MODE in ("probe","sample"):
            for n,entry in enumerate(ARGS):
                k,yaw,x,y=map(float,entry.split(","))
                c=Case(n,KINDS[int(k)],x*.001,y*.001,yaw)
                try: f.run(c,MODE=="sample")
                except ValueError as e: print("INVALID",c,e)
    finally:
        f.close()
    print("COMPLETE",MODE,flush=True)

if __name__=="__main__":
    try: main()
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    sim.app.close()
