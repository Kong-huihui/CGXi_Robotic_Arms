"""Interactive, isolated LeRobot ACT evaluation for the CGXi dual G6 stage."""
import os
import sys
import hashlib
import time
import gc
import traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parent
TRAIN=ROOT.parent/"side_training"
sys.path[:0]=[str(ROOT.parent.parent),str(TRAIN)]
import g6_live as sim
import carb
import numpy as np
import omni.physx
from pxr import Gf, PhysicsSchemaTools
from playback import Client
from placement import Placement,DEFAULT
from panel import TestPanel
from monitor import Monitor
from vla.collect import TOY, LINKS, Cameras, observed
from vla.rollout import PolicyDriver
from vla.tasks import GOAL

VERIFY=os.getenv("ACT_VERIFY")=="1"
RUNTIME=ROOT/"runtime"
PRESETS={"stand":(0,0,0),"left":(0,-90,0),"right":(0,90,0),"up":(-90,0,0),"down":(90,0,0)}

def contact_monitor(driver,side):
    # Side pickups squeeze across the rigid Y faces of the head, not its X springs.
    paths={driver.ctrl.arms[j].view.link_paths[0][idx]:(j,k)
           for j in range(2) for k,idx in enumerate(driver.pads[j])}
    def receive(headers,data):
        for h in headers:
            if not h.num_contact_data: continue
            actors={str(PhysicsSchemaTools.intToSdfPath(v)) for v in (h.actor0,h.actor1)}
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

def centre(pose):
    x,y,z,w=pose[3:].astype(float)
    return pose[:3]+.093*np.array([2*(x*z+w*y),2*(y*z-w*x),1-2*(x*x+y*y)])

def log(*args):
    print("ACT_LIVE",*args,flush=True)


class Workbench:
    def __init__(self):
        self.ctx=sim.omni.usd.get_context()
        for _ in range(140): sim.app.update()
        if not self.ctx.open_stage(str(sim.SCENE)):
            raise RuntimeError("Cannot open plush scene")
        self.stage=self.ctx.get_stage()
        self.timeline=sim.omni.timeline.get_timeline_interface()
        self.selection=self.ctx.get_selection()
        self.timeline.stop()
        self.timeline.set_end_time(86400.)
        sim.configure_timing(self.stage,self.timeline)
        assert (sim.CONTROL_HZ,sim.PHYSICS_HZ,sim.RENDER_HZ,sim.GRIP_PERCENT)==(20,240,60,20)
        settings=carb.settings.get_settings()
        settings.set_bool("/physics/disableContactProcessing",False)
        settings.set_int("/rtx/post/aa/op",0)
        for _ in range(60): sim.app.update()
        self.view="Close up"
        sim.select_view(self.view)
        self.place=Placement(self.stage)
        self.panel=TestPanel()
        self.panel.set_values(self.place.pose)
        self.state="LOADING"
        self.resuming=False
        self.monitor=None
        self.sub=self.driver=self.loop=self.client=self.cams=None
        for _ in range(7): sim.app.update()
        self.worker()
        self.edit(DEFAULT)
        log("READY",self.place.pose,"title",self.panel.window.title)

    def worker(self):
        if self.client and self.client.proc.poll() is None: return
        checkpoint=TRAIN/"results/pretrained_model/model.safetensors"
        log("MODEL",checkpoint,hashlib.sha256(checkpoint.read_bytes()).hexdigest())
        self.client=Client()
        log("WORKER_READY",self.client.proc.pid)

    def change(self,state,message):
        self.state=state
        self.panel.stage(state,message)

    def stop(self):
        self.sub=None
        if self.driver:
            self.driver.events=None
        if self.loop:
            self.loop.ctrl=None
            self.loop.pick=None
            self.loop.skin.update(np.zeros(4))
        self.loop=self.driver=None
        if getattr(self,"viewport",None): self.viewport.updates_enabled=True
        if self.monitor:
            self.monitor.close()
            self.monitor=None
        if self.cams:
            self.cams.close()
            self.cams=None
        self.timeline.stop()
        for _ in range(5):
            if sim.app.is_running(): sim.app.update()
        gc.collect()

    def select(self):
        self.selection.set_selected_prim_paths([TOY],False)

    def edit(self,pose=None):
        saved=list(self.place.pose if pose is None else pose)
        if self.state!="EDIT" or not self.timeline.is_stopped(): self.stop()
        self.place.edit(saved)
        self.panel.set_values(self.place.pose)
        self.panel.progress.text="Ready    /    Adjust the toy, then press Run ACT."
        self.panel.grips.text="Grippers    L  --      R  --    /    Force 20%"
        self.change("EDIT","Model loaded. Drag the toy or change the fields.")
        self.select()
        log("EDIT",self.place.pose)

    def sync(self):
        if self.panel.pending:
            self.place.apply(self.panel.values())
            self.panel.pending=False
        elif self.place.sync_gizmo():
            self.panel.set_values(self.place.pose)
        chosen=self.selection.get_selected_prim_paths()
        if len(chosen)==1 and chosen[0].startswith(TOY+"/"): self.select()

    def preset(self,key):
        pose=list(self.place.pose)
        if key=="default": pose=list(DEFAULT)
        elif key=="ground": pose[2]=0
        else: pose[2:]=[0,*PRESETS[key]]
        self.place.apply(pose)
        self.panel.set_values(pose)
        self.select()

    def begin(self):
        if self.state=="FINISHED": self.edit()
        self.sync()
        self.selection.clear_selected_prim_paths()
        self.worker()
        self.client.proc.stdin.write(b"R")
        self.client.proc.stdin.flush()
        axis=self.place.commit_for_physics()
        # Fresh render products avoid carrying image history between placements.
        from omni.kit.viewport.utility import get_active_viewport
        self.viewport=get_active_viewport()
        self.viewport.updates_enabled=False
        self.cams=Cameras()
        self.monitor=Monitor(self.stage,self.cams)
        self.monitor.view(self.view)
        self.side=axis[2]<.85
        self.limit=680 if self.side else 540
        self.settle=100  # Allow the three render products to converge before ACT sees them.
        self.ticks=0
        self.n=0
        self.samples=[]
        self.left=self.right=False
        self.both=0
        self.high=0.
        self.change("SETTLING","Letting the toy settle under gravity...")
        self.panel.progress.text="Waiting for the three camera feeds"
        self.panel.result.text="Target    X 205   Y -272 mm    /    < 5 mm"
        self.timeline.play()
        log("BEGIN",self.place.pose,"axis",axis,"duration",self.limit/20)

    def activate(self):
        self.loop=sim.PhysicsLoop(sim.Controller())
        self.driver=self.loop.pick=PolicyDriver(self.loop.ctrl)
        self.driver.events=None
        self.driver.events=contact_monitor(self.driver,self.side)
        self.reference=centre(self.driver.observation()[0])
        self.sub=omni.physx.get_physx_interface().subscribe_physics_on_step_events(
            self.loop.before_step,pre_step=True,order=0)
        self.change("RUNNING","ACT is controlling both arms and grippers.")
        log("START",self.reference.round(5))

    def sense(self):
        state,obj=observed(self.driver)
        tip_contacts=self.driver.time-self.driver.seen<.065
        grip=tip_contacts.all(axis=1)
        height=centre(obj)[2]-self.reference[2]
        self.high=max(self.high,height)
        if height>.09:
            if grip[0] and not grip[1]: self.left=True
            if self.left and grip.all(): self.both+=1
            if self.both>=2 and grip[1] and not grip[0]: self.right=True
        self.samples.append(obj)
        if self.monitor: self.monitor.refresh()
        if self.n%3==0:
            self.panel.progress.text=(f"{self.n/20:5.2f} / {self.limit/20:.0f} s     Max lift  {1000*self.high:.0f} mm"
                                      +("    Handoff" if self.right else ""))
            self.panel.grips.text=f"Opening     L  {state[6]:.1f} mm       R  {state[13]:.1f} mm"
        if self.n%120==0:
            log("STEP",self.n,obj[:3].round(4),state[[6,13]].round(1))
        if obj[2]<.70:
            self.finish(fall=True)
            return
        rgb=self.cams.read()
        self.driver.command=self.client.predict(state,rgb)
        self.n+=1

    def finish(self,fall=False):
        self.timeline.pause()
        if hasattr(self.timeline,"commit"): self.timeline.commit()
        final,_,gaps=self.driver.observation()
        error=float(np.linalg.norm(final[:3]-[*GOAL,.8])*1000)
        released=gaps.min()>.14 and not (self.driver.time-self.driver.seen<.065).any()
        stable=len(self.samples)>=10 and np.ptp(np.array(self.samples[-10:])[:,:3],axis=0).max()<.001
        upright=abs(final[6])>.95 and abs(final[2]-.8)<.001
        reason=("Fell" if fall else "Missed pick" if not self.left else
                "Missed handoff" if not self.right else "Not upright" if not upright else
                "Still held" if not released else "Unsettled" if not stable else
                "Off target" if error>=5 else "PASS")
        self.passed=reason=="PASS"
        self.change("FINISHED","Run again from this pose, or use Edit / reset.")
        self.panel.progress.text=f"{self.n/20:.2f} s     Max lift  {1000*self.high:.0f} mm"
        self.panel.show_result(f"{reason}     /     Target distance   {error:.2f} mm",self.passed)
        log("RESULT",reason,"mm",round(error,3),"shared",self.both,"steps",self.n,
            "physics",self.loop.ctrl.physics_steps)

    def handle(self,cmd):
        if cmd.startswith("view:"):
            self.view=cmd[5:]
            if self.monitor: self.monitor.view(self.view)
            else: sim.select_view(cmd[5:])
        elif cmd=="edit": self.edit()
        elif cmd=="run" and self.state in ("EDIT","FINISHED"):
            self.begin()
        elif cmd=="pause" and self.state=="RUNNING":
            self.timeline.pause()
            if hasattr(self.timeline,"commit"): self.timeline.commit()
            self.change("PAUSED","Resume to continue or reset to edit.")
        elif cmd=="pause" and self.state=="PAUSED":
            self.resuming=True
            self.timeline.play()
            if hasattr(self.timeline,"commit"): self.timeline.commit()
            self.change("RUNNING","ACT is controlling both arms and grippers.")
        elif self.state=="EDIT":
            if cmd=="select": self.select()
            elif cmd in (*PRESETS,"default","ground"): self.preset(cmd)

    def update(self):
        if self.panel.request:
            cmd=self.panel.request
            self.panel.request=None
            self.handle(cmd)
        if self.state=="EDIT":
            if not self.timeline.is_stopped():
                self.edit()
            self.sync()
            sim.app.update()
        elif self.state=="SETTLING":
            sim.app.update()
            self.ticks+=1
            if self.ticks%3==0: self.monitor.refresh()
            if self.ticks in (15,50,120,200): log("SETTLING",self.ticks,[a.get_data().shape for a in self.cams.rgb],self.ctx.get_stage()==self.stage)
            if self.ticks>240: raise RuntimeError("Camera initialization timed out")
            if self.ticks>=self.settle and all(a.get_data().shape[:2]==(160,256) for a in self.cams.rgb):
                self.activate()
        elif self.state=="RUNNING":
            if self.timeline.is_stopped():
                self.edit()
                return
            if self.timeline.is_playing():
                self.resuming=False
            elif not self.resuming:
                self.change("PAUSED","Resume to continue or reset to edit.")
                sim.app.update()
                return
            # Read new images once per issued waypoint. A GUI pause can fall on any
            # render frame inside the current twelve-substep control period.
            ctrl=self.loop.ctrl
            if ctrl.control_points==self.n and self.n<self.limit:
                self.sense()
                if self.state!="RUNNING": return
            self.loop.update()
            if not self.n-1<=ctrl.control_points<=self.n:
                raise RuntimeError(f"Lost step synchronization: {ctrl.control_points} / {self.n}")
            if ctrl.control_points==self.limit:
                self.finish()
        elif self.state in ("PAUSED","FINISHED"):
            sim.app.update()
            if self.monitor: self.monitor.refresh()
            if self.timeline.is_stopped(): self.edit()
            elif self.timeline.is_playing():
                if self.state=="FINISHED": self.timeline.pause()
                else: self.change("RUNNING","ACT is controlling both arms and grippers.")

    def close(self):
        self.sub=None
        if self.driver: self.driver.events=None
        if self.monitor: self.monitor.close()
        if self.client: self.client.close()
        if self.cams: self.cams.close()

def capture(name):
    import omni.kit.renderer_capture as capture_api
    capture_api.acquire_renderer_capture_interface().capture_next_frame_swapchain(str(RUNTIME/(name+".png")))

def verify(bench):
    """Use the same handlers as the UI and return to an editable, stopped stage."""
    def frames(count):
        for _ in range(count):
            if not sim.app.is_running(): raise RuntimeError("Window closed")
            bench.update()
    def click(key):
        bench.panel.press(key)
        frames(1)
    frames(20)
    capture("editor")
    frames(5)
    for preset in ("stand","right","up","down","left","stand"): click(preset)
    bench.panel.fields[0].model.set_value(-144.)
    frames(2)
    assert abs(bench.place.pose[0]+144)<.01
    click("run")
    for _ in range(250):
        if bench.state!="SETTLING": break
        frames(1)
    frames(44)
    assert bench.n>0 and bench.driver is not None
    click("pause")
    steps=bench.loop.ctrl.physics_steps
    frames(5)
    assert steps==bench.loop.ctrl.physics_steps
    click("pause")
    frames(4)
    assert bench.n>10
    log("RESUMED",bench.n,bench.loop.ctrl.physics_steps)
    for _ in range(1900):
        if bench.state=="FINISHED": break
        if bench.state=="EDIT": raise RuntimeError("Verification interrupted")
        frames(1)
    assert bench.state=="FINISHED"
    frames(10)
    capture("upright")
    frames(6)
    log("UPRIGHT_CHECK",bench.passed)
    click("edit")
    click("default")
    old=bench.place.read()
    bench.place.toy.GetAttribute("xformOp:translate").Set(Gf.Vec3d(-.161,-.27,float(old[2]-.093)))
    frames(3)
    assert abs(bench.panel.values()[0]+161)<.01
    click("default")
    log("EDIT_RESET_CHECK_OK")
    click("run")
    for i in range(2400):
        if bench.state=="FINISHED": break
        if bench.state=="EDIT": raise RuntimeError("Verification interrupted")
        if bench.n==455 and bench.loop.ctrl.physics_steps%12==4: capture("handoff")
        frames(1)
    assert bench.state=="FINISHED"
    frames(15)
    capture("result")
    frames(6)
    log("VERIFIED","PASS" if bench.passed else "DONE")
    click("edit")
    frames(10)

def main():
    bench=Workbench()
    if VERIFY:
        try:
            verify(bench)
            bench.panel.show_result("Check passed. Ready for your test." if bench.passed else "Last test missed. Ready to edit.",bench.passed)
        except Exception:
            traceback.print_exc()
            bench.edit(DEFAULT)
            bench.panel.show_result("Check interrupted. See runtime log.",False)
    for _ in range(15): bench.update()
    log("INTERACTIVE",os.getpid(),bench.state,bench.place.pose)
    if VERIFY: capture("ready")
    try:
        while sim.app.is_running() and bench.ctx.get_stage()==bench.stage:
            if (RUNTIME/"close").exists():
                (RUNTIME/"close").unlink()
                break
            before=time.monotonic()
            try:
                bench.update()
            except Exception as exc:
                traceback.print_exc()
                bench.edit()
                bench.panel.show_result(str(exc)[:49],False)
            delay=1./(60 if bench.state in ("RUNNING","SETTLING") else 30)
            time.sleep(max(0.,delay-(time.monotonic()-before)))
    finally:
        bench.close()

if __name__=="__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        sim.app.close()
