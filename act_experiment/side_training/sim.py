"""Single-task side pickup. This code runs exclusively inside Isaac Sim."""
import gc, json, os, sys
from pathlib import Path
from dataclasses import replace
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent.parent))
import g6_live as sim
import carb
import numpy as np
import omni.physx
from pxr import PhysicsSchemaTools
from vla.collect import Cameras, observed, spawn, LINKS, TOY, STEPS
from vla.rollout import PolicyDriver
from vla.tasks import tasks
import motion

MODE=os.environ["SIDE_MODE"]
IDS=[int(v) for v in os.environ["SIDE_IDS"].split(",") if v]
OUT=ROOT/"results"
def lay_on_side(stage,rest,task):
    from pxr import Gf,Usd,UsdGeom
    # The USD origin is at the soles. Rotate the whole assembly about the original
    # nominal centre of mass. The widest collider extends 38 mm to either side.
    turn=Gf.Rotation(Gf.Vec3d(0,1,0),-90.)
    pivot=rest[TOY]+Gf.Vec3d(0,0,.093)
    centre=Gf.Vec3d(*task.start,.842)
    with Usd.EditContext(stage,stage.GetRootLayer()):
        for path,p in rest.items():
            prim=stage.GetPrimAtPath(path)
            prim.GetAttribute("xformOp:translate").Set(centre+turn.TransformDir(p-pivot))
            attr=prim.GetAttribute("xformOp:orient")
            if not attr:
                attr=UsdGeom.Xformable(prim).AddOrientOp(UsdGeom.XformOp.PrecisionDouble).GetAttr()
            attr.Set(turn.GetQuat())


def contact_monitor(driver,side):
    # Side pickups squeeze across the rigid Y faces of the head, not its X springs.
    paths={driver.ctrl.arms[j].view.link_paths[0][idx]:(j,k)
           for j in range(2) for k,idx in enumerate(driver.pads[j])}
    seen_pairs=set()
    def receive(headers,data):
        for h in headers:
            if not h.num_contact_data: continue
            actors={str(PhysicsSchemaTools.intToSdfPath(v)) for v in (h.actor0,h.actor1)}
            if MODE=="probe" and tuple(sorted(actors)) not in seen_pairs:
                print("COLLISION",driver.time,actors,flush=True)
                seen_pairs.add(tuple(sorted(actors)))
            for pad in actors.intersection(paths):
                j,k=paths[pad]
                selected=LINKS[2*j:2*j+2]
                if side and j==0: selected=[TOY,*selected]
                if actors.isdisjoint(selected): continue
                a=h.contact_data_offset
                impulse=sum((np.asarray(data[i].impulse) for i in range(a,a+h.num_contact_data)),np.zeros(3))
                driver.impulses[j,k]+=impulse
                if np.linalg.norm(impulse)>.1*driver.ctrl.physics_dt:
                    driver.seen[j,k]=driver.time
                    driver.counts[j,k]+=1
    return omni.physx.get_physx_simulation_interface().subscribe_contact_report_events(receive)

class Demonstrator(PolicyDriver):
    def control_point(self):
        q,gaps,self.phase,self.target=motion.waypoint(self.start,self.time)
        self.ctrl.goal[:]=q
        return gaps

def probe_contacts(loop,task):
    side=task.episode>=20
    driver=loop.pick=Demonstrator(loop.ctrl)
    driver.start=task.start
    driver.target=np.zeros((2,3))
    driver.events=None
    driver.events=contact_monitor(driver,side)
    try:
        for i in range(motion.DURATION*20):
            obs,tips,gap=driver.observation()
            for _ in range(3): loop.update()
            if i%20==0 or i in (193,206,390,411,429,551,600,625):
                f=np.linalg.norm(driver.impulses,axis=2).flatten()/loop.ctrl.physics_dt
                print('P',i/20,'root',(obs[:3]*1000).round(1),'qy',round(float(obs[4]),3),
                    'tips',(tips.ravel()*1000).round(0),'gap',(gap*1000).round(1),'N',f.round(1),flush=True)
        print('END',driver.observation()[0],driver.counts,flush=True)
    finally:
        driver.events=None
        loop.pick=None


from episodes import summarize
from playback import Recording, Client

def record(loop,task,cams,client=None,video=None):
    training=client is None
    if training:
        assert task.episode in range(20,25)
    assert (sim.CONTROL_HZ,sim.PHYSICS_HZ,sim.RENDER_HZ,sim.GRIP_PERCENT)==(20,240,60,20)
    side=task.episode>=20
    steps=motion.DURATION*20 if side else STEPS
    folder=ROOT/("data" if training else "results/test")/f"episode_{task.episode:02d}"
    folder.mkdir(exist_ok=True,parents=True)
    driver=loop.pick=Demonstrator(loop.ctrl) if training else PolicyDriver(loop.ctrl)
    driver.events=None
    driver.events=contact_monitor(driver,side)
    if training:
        driver.start=task.start
        frames=np.lib.format.open_memmap(folder/"rgb.npy",mode="w+",dtype=np.uint8,shape=(steps,3,160,256,3))
    else:
        client.proc.stdin.write(b"R")
    rows=[]
    phases=[]
    ctrl=loop.ctrl
    try:
        for i in range(steps):
            state,obj=observed(driver)
            rgb=cams.read()
            if training:
                frames[i]=rgb
            else:
                if video: video.capture()
                driver.command=client.predict(state,rgb)
            touch=driver.time-driver.seen<.065
            compression=driver.compression()*1000
            force=np.linalg.norm(driver.impulses,axis=2).flatten()/ctrl.physics_dt
            if i%120==0:
                print("STEP",task.episode,i,obj[:3].round(4),state[[6,13]].round(1),flush=True)
            for _ in range(3): loop.update()
            action=np.column_stack((ctrl.end,[p[1]*1000 for p in ctrl.gap_segments])).flatten()
            rows.append((state,action,obj,touch,compression,force,action if training else driver.command))
            phases.append(driver.phase)
            if obj[2]<.70: break
        state,action,pose,touch,compression,force,raw=map(np.stack,zip(*rows))
        final,_,gap=driver.observation()
        assert ctrl.control_points==len(rows) and ctrl.physics_steps==12*len(rows)
        assert np.isfinite(np.hstack((state,action,pose,force,compression,raw))).all()
        result=summarize(task,pose,touch,final,gap)
        result.update(split="train" if training else "test",instruction=task.instruction,
                      cameras=["Overhead","Left wrist","Right wrist"])
        print("RESULT",json.dumps(result,ensure_ascii=False),flush=True)
        if training:
            assert result["success"] and len(rows)==steps
            assert np.all(np.median(force[260:370,:2],axis=0)>1)
            assert np.all(np.median(force[460:580,2:],axis=0)>1)
            frames.flush()
            for v in range(3):
                sample=frames[::30,v].astype(float)
                assert sample.std()>5 and np.max(np.abs(np.diff(sample,axis=0)).mean((1,2,3)))>1
            del frames
        np.savez_compressed(folder/"signals.npz",state=state.astype("f"),action=action.astype("f"),pose=pose,
                            time_s=np.arange(len(rows))/20,phase=phases,touch=touch,force_N=force.astype("f"),
                            compression_mm=compression.astype("f"),final=final,final_gap=gap,prediction=raw)
        (folder/"episode.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    finally:
        driver.events=None
        loop.pick=None

def main():
    context=sim.omni.usd.get_context()
    assert context.open_stage(str(sim.SCENE))
    stage=context.get_stage()
    timeline=sim.omni.timeline.get_timeline_interface()
    carb.settings.get_settings().set_bool("/physics/disableContactProcessing",False)
    timeline.set_end_time(86400.)
    sim.configure_timing(stage,timeline)
    rest={path:stage.GetPrimAtPath(path).GetAttribute("xformOp:translate").Get() for path in [TOY,*LINKS]}
    cases=tasks()+[replace(tasks()[0],episode=i+20,start=(x/1000,y/1000)) for i,(x,y) in enumerate([*motion.STARTS,(-148,-272)])]
    cams=None if MODE=="probe" else Cameras()
    client=Client() if MODE=="test" else None
    selection=IDS or {"test":[16,17,18,19,25],"probe":[25],"collect":list(range(20,25))}[MODE]
    if MODE=="collect": assert set(selection)<=set(range(20,25))
    if MODE=="test": assert set(selection)<={16,17,18,19,25}
    if MODE=="probe": assert set(selection)<=set(range(20,26))
    for idx in sorted(selection):
        task=cases[idx]
        if MODE=="collect" and (ROOT/"data"/f"episode_{idx:02d}"/"episode.json").exists():
            continue
        if task.episode>=20:
            lay_on_side(stage,rest,task)
        else:
            spawn(stage,rest,task)
        video=None
        if MODE=="test" and idx==25:
            video=Recording(stage,OUT/"test"/"episode_25")
        timeline.play()
        for _ in range(40 if task.episode>=20 else 14): sim.app.update()
        if cams:
            for _ in range(240):
                if (all(a.get_data().shape[:2]==(160,256) for a in cams.rgb)
                      and (not video or video.rgb.get_data().shape[:2]==(720,1280))): break
                sim.app.update()
            else: raise RuntimeError("Camera startup timeout")
        loop=sim.PhysicsLoop(sim.Controller())
        sub=omni.physx.get_physx_interface().subscribe_physics_on_step_events(loop.before_step,pre_step=True,order=0)
        try:
            if MODE=="probe": probe_contacts(loop,task)
            else: record(loop,task,cams,client,video)
        finally:
            sub=None
            if video: video.close()
            loop.skin.update(np.zeros(4))
            loop.ctrl=None
            del loop
            timeline.stop()
            for _ in range(5): sim.app.update()
            gc.collect()
    if client: client.close()
    if cams: cams.close()
    print("COMPLETE",MODE,flush=True)

try:
    main()
except BaseException:
    import traceback
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sim.app.close()
