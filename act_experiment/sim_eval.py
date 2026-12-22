"""Isolated, headless Isaac Sim runner. The ACT policy stays in the LeRobot Python process."""
import gc
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent))
import g6_live as sim
import carb
import numpy as np
import omni.physx
from vla.collect import Cameras, observed, spawn, LINKS, TOY, STEPS
from vla.rollout import PolicyDriver
from vla.tasks import tasks

MODE=os.environ.get("ACT_EVAL","rollout")
EXTRA={"shifted":(20,(-.198,-.272)), "near":(21,(-.178,-.272)), "side":(22,(-.148,-.272))}
assert MODE=="rollout" or MODE in EXTRA
OUT=ROOT/"output"/"act"/MODE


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
            UsdGeom.Xformable(prim).AddOrientOp(UsdGeom.XformOp.PrecisionDouble).Set(turn.GetQuat())


def body_centre(pose):
    # Track the same body point when the feet are no longer on the table. XYZW.
    x,y,z,w=pose[3:].astype(float)
    return pose[:3]+.093*np.array([2*(x*z+w*y),2*(y*z-w*x),1-2*(x*x+y*y)])


def arm_contacts(hits):
    from pxr import PhysicsSchemaTools
    bodies=set([TOY,*LINKS])
    def receive(headers,data):
        for h in headers:
            if h.num_contact_data:
                actors={str(PhysicsSchemaTools.intToSdfPath(v)) for v in (h.actor0,h.actor1)}
                if actors & bodies:
                    for path in actors:
                        if path.startswith(("/World/LeftArm/","/World/RightArm/")):
                            hits[path]=hits.get(path,0)+1
    return omni.physx.get_physx_simulation_interface().subscribe_contact_report_events(receive)


class Recording:
    """Additional fixed observer, never passed to the policy."""
    def __init__(self,stage):
        import omni.replicator.core as rep
        from pxr import Gf,Usd,UsdGeom
        with Usd.EditContext(stage,stage.GetSessionLayer()):
            path="/World/ACT_Observer"
            camera=UsdGeom.Camera.Define(stage,path)
            matrix=Gf.Matrix4d().SetLookAt(Gf.Vec3d(-.09,-1.08,1.205),
                        Gf.Vec3d(.005,-.272,.978),Gf.Vec3d(0,0,1)).GetInverse()
            camera.AddTransformOp().Set(matrix)
            camera.CreateHorizontalApertureAttr(20.96)
            camera.CreateVerticalApertureAttr(11.79)
            camera.CreateFocalLengthAttr(16.)
            camera.CreateClippingRangeAttr(Gf.Vec2f(.01,20.))
            camera.CreateFStopAttr(0.)
        self.product=rep.create.render_product(path,(1280,720))
        self.rgb=rep.AnnotatorRegistry.get_annotator("rgb")
        self.rgb.attach(self.product)
        self.proc=subprocess.Popen(["/usr/bin/ffmpeg","-hide_banner","-loglevel","error",
            "-y","-f","rawvideo","-pix_fmt","rgb24","-s","1280x720","-framerate","20",
            "-i","pipe:0","-an","-c:v","libx264","-threads","4","-preset","veryfast",
            "-crf","17","-pix_fmt","yuv420p","-movflags","+faststart",str(OUT/"fixed.mp4")],
            stdin=subprocess.PIPE,env={"PATH":"/usr/bin:/bin","HOME":os.environ["HOME"]})

    def capture(self):
        frame=self.rgb.get_data()
        assert frame.shape[:2]==(720,1280) and frame.dtype==np.uint8
        self.proc.stdin.write(frame[:,:,:3].tobytes())

    def close(self):
        self.proc.stdin.close()
        self.rgb.detach(self.product)
        self.product.destroy()
        if self.proc.wait(timeout=30):
            raise RuntimeError("Failed to encode simulation recording")


class Client:
    def __init__(self):
        env={k:v for k,v in os.environ.items() if k in (
            "HOME","TMPDIR","XDG_RUNTIME_DIR","XDG_CACHE_HOME","XDG_CONFIG_HOME","XDG_DATA_HOME",
            "TORCH_HOME","CUDA_CACHE_PATH","PYTHONNOUSERSITE","PYTHONDONTWRITEBYTECODE",
            "HF_HUB_OFFLINE","HF_HOME","HF_HUB_DISABLE_TELEMETRY","LANG","OMP_NUM_THREADS",
            "OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","CUDA_VISIBLE_DEVICES")}
        env["PATH"]="/usr/bin:/bin"
        self.proc=subprocess.Popen([str(ROOT/".env/bin/python"),"-B","-u",
                                    str(ROOT/"experiment.py"),"serve"],
                                   stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=env,cwd=ROOT)
        if self.proc.stdout.readline()!=b"READY\n":
            raise RuntimeError("LeRobot policy did not load")

    def predict(self, state, images):
        stream=self.proc.stdin
        stream.write(b"O"+state.astype("<f4").tobytes()+images.tobytes())
        stream.flush()
        result=np.frombuffer(self.proc.stdout.read(14*4),dtype="<f4")
        if result.shape!=(14,) or not np.isfinite(result).all():
            raise RuntimeError("Invalid ACT output")
        return result

    def close(self):
        self.proc.stdin.close()
        if self.proc.wait(timeout=20):
            raise RuntimeError("ACT subprocess exited early")


def trial(loop, client, cams, task, recording=None):
    client.proc.stdin.write(b"R")
    loop.pick=driver=PolicyDriver(loop.ctrl)
    states,cmds,poses,touches=[],[],[],[]
    hits={}
    tip_positions=[]
    monitor=arm_contacts(hits) if MODE=="side" else None
    try:
        if MODE=="side":
            rest=driver.observation()[0]
            print("SIDE_REST",rest,body_centre(rest),flush=True)
            assert abs(1-2*float(rest[3:5]@rest[3:5]))<.05
            assert np.linalg.norm(body_centre(rest)-[*task.start,.838])<.002
        for i in range(STEPS):
            state,obj=observed(driver)
            if MODE=="side":
                tip_positions.append(driver.observation()[1])
            if i==0 and MODE!="side":
                assert np.linalg.norm(obj[:2]-task.start)<.001
            if recording:
                recording.capture()
            states.append(state)
            poses.append(obj)
            touches.append(driver.time-driver.seen < .065)
            driver.command=client.predict(state,cams.read())
            cmds.append(driver.command)
            for _ in range(sim.RENDER_HZ//sim.CONTROL_HZ):
                loop.update()
            if i%100==0:
                print("ACT_STEP",task.episode,i,obj[:3].round(4),state[[6,13]].round(2),flush=True)
            if (MODE!="side" and i==320 and max(a[2] for a in poses)<.89) or obj[2]<.72:
                break
        final,_,gap=driver.observation()
        assert len(states)==loop.ctrl.control_points and loop.ctrl.physics_steps==len(states)*12
        z=np.array(poses)[:,2]
        if MODE=="side":
            centres=np.stack([body_centre(p) for p in [*poses,final]])
            z=.8+centres[:-1,2]-centres[0,2]
        contact=np.all(touches,axis=2)
        elevated=z>.89
        left=bool(np.any(elevated & contact[:,0] & ~contact[:,1]))
        shared=int(np.count_nonzero(elevated & contact.all(1)))
        right=bool(np.any(elevated & contact[:,1] & ~contact[:,0]))
        error=float(np.linalg.norm(final[:3]-[*task.goal,.8])*1000)
        success=bool(left and shared>=2 and right and error<5 and abs(final[6])>.95 and gap.min()>.14)
        result=dict(episode=task.episode,steps=len(states),replan_steps=1,
                    max_lift_mm=round(float(z.max()-.8)*1000,2),left_carry=left,
                    dual_contact_samples=shared,right_carry=right,
                    final_error_mm=round(error,2),success=success)
        if recording:
            weights=OUT.parent/"pretrained_model/model.safetensors"
            result.update(start_mm=(poses[0][:3].astype(float)*1000).round(2).tolist(),
                          goal_mm=[*np.multiply(task.goal,1000),800],
                          end_mm=(final[:3].astype(float)*1000).round(2).tolist(),
                          weights_sha256=hashlib.sha256(weights.read_bytes()).hexdigest())
        if MODE=="side":
            result.update(arm_contact_reports=hits,centre_start_mm=(centres[0]*1000).round(3).tolist(),
                          centre_end_mm=(centres[-1]*1000).round(3).tolist(),
                          max_centre_motion_mm=round(float(np.linalg.norm(centres-centres[0],axis=1).max()*1000),4),
                          min_left_pad_midpoint_z_mm=round(1000*min(t[0,2] for t in tip_positions),3))
        prefix=OUT/f"episode_{task.episode:02d}"
        np.savez_compressed(prefix.with_suffix(".npz"),state=states,prediction=cmds,tips=tip_positions,
                            pose=poses,touch=touches,final=final,final_gap=gap)
        prefix.with_suffix(".json").write_text(json.dumps(result,indent=2)+"\n")
        print("ACT_RESULT",result,flush=True)
    finally:
        monitor=None
        driver.events=None
        loop.pick=None


def main():
    OUT.mkdir(exist_ok=True,parents=True)
    context=sim.omni.usd.get_context()
    assert context.open_stage(str(sim.SCENE))
    stage=context.get_stage()
    timeline=sim.omni.timeline.get_timeline_interface()
    carb.settings.get_settings().set_bool("/physics/disableContactProcessing",False)
    timeline.set_end_time(86400.)
    sim.configure_timing(stage,timeline)
    rest={path:stage.GetPrimAtPath(path).GetAttribute("xformOp:translate").Get()
          for path in [TOY,*LINKS]}
    client=Client()
    cameras=Cameras()
    recording=None
    try:
        cases=[task for task in tasks() if task.split=="val"]
        if MODE in EXTRA:
            # Move the toy only at spawn. The policy never receives the coordinates.
            episode,start=EXTRA[MODE]
            assert start not in [t.start for t in tasks()]
            cases=[replace(cases[-1],episode=episode,split=MODE,start=start)]
            recording=Recording(stage)
        for task in cases:
            if MODE=="side":
                lay_on_side(stage,rest,task)
            else:
                spawn(stage,rest,task)
            timeline.play()
            for _ in range(60 if MODE=="side" else 14):
                sim.app.update()
            for _ in range(240):
                if (all(a.get_data().shape[:2]==(160,256) for a in cameras.rgb) and
                        (not recording or recording.rgb.get_data().shape[:2]==(720,1280))):
                    break
                sim.app.update()
            else:
                raise RuntimeError("RGB camera startup timeout")
            loop=sim.PhysicsLoop(sim.Controller())
            sub=omni.physx.get_physx_interface().subscribe_physics_on_step_events(
                loop.before_step,pre_step=True,order=0)
            try:
                trial(loop,client,cameras,task,recording)
            finally:
                sub=None
                loop.skin.update(np.zeros(4))
                loop.ctrl=None
                del loop
                timeline.stop()
                for _ in range(5):
                    sim.app.update()
                gc.collect()
    finally:
        if recording:
            recording.close()
        client.close()
        cameras.close()


try:
    main()
except Exception:
    import traceback
    traceback.print_exc()
    raise
finally:
    sim.app.close()
