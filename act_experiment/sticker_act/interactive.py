"""Sticker ACT workbench. The simulator's original examples and weights remain read-only."""
import sys,time,os,json,traceback,asyncio,random,math,hashlib
from pathlib import Path
from bridge import ROOT,DATA,ARGS,sim,np,Case,contacts,Inference,assess
import live
import omni.ui as ui
from task import ORIGIN,RADIUS,KINDS

CHECK=os.environ["STICKER_MODE"]=="ui-check"
MODEL=ROOT/'run'
if ARGS:
    MODEL=MODEL/f'epoch_{int(ARGS[0]):02d}'
elif (MODEL/'evaluation.json').is_file():
    recommended=json.loads((MODEL/'evaluation.json').read_text())['recommended_epoch']
    MODEL=MODEL/f'epoch_{int(recommended):02d}'
# These references exist only in this isolated Isaac Sim interpreter.
sim.SCENE=DATA.parent/'results/CGXi_Sticker.usda'
live.RUNTIME=Path(os.environ["STICKER_WORK"])
live.DEFAULT=[-45.,-272.,0.,0.,-90.,0.]
live.PRESETS.update(right=(0,90,180),up=(-90,0,90),down=(90,0,-90),crown=(180,-90,0))
live.contact_monitor=lambda driver,side: contacts(driver)
TARGET="Blue sticker   /   Feet inside R 50 mm"

class StickerBench(live.Workbench):
    def __init__(self):
        super().__init__()
        if not CHECK:
            from omni.kit.viewport.utility import get_active_viewport
            self.change("LOADING","Waiting for the viewport")
            task=asyncio.ensure_future(get_active_viewport().wait_for_rendered_frames(3))
            deadline=time.monotonic()+180
            while not task.done() and sim.app.is_running() and time.monotonic()<deadline:
                sim.app.update()
                time.sleep(.005)
            task.result()
            self.change("EDIT","Adjust the pose, then press Run ACT.")
        self.starts=ui.Window("Sticker ACT  |  Starts",width=384,height=173,position_x=1480,position_y=649,
                              raster_policy=ui.RasterPolicy.NEVER)
        def button(label,cmd):
            b=ui.Button(label,clicked_fn=lambda:self.panel.press(cmd))
            self.panel.edits.append(b)
        with self.starts.frame:
            with ui.VStack(height=0,spacing=6):
                ui.Label("Sticker radius 50 mm   /   Start radius 100 mm",height=20)
                with ui.HStack(height=28,spacing=5):
                    button("Head right","crown")
                    button("Random XY","random")
                    button("Random pose","any")
                ui.Label("Held-out poses",height=20)
                for group in [[(10,"Stand"),(24,"Left"),(25,"Right")],[(56,"Face up"),(57,"Face down"),(58,"Head right")]]:
                    with ui.HStack(height=26,spacing=4):
                        for i,label in group: button(f"#{i}  {label}",f"id:{i}")

    def worker(self):
        if self.client and self.client.proc.poll() is None:return
        path=MODEL/'pretrained_model'
        h=hashlib.sha256((path/'model.safetensors').read_bytes()).hexdigest()
        assert h in (MODEL/'weights.sha256').read_text()
        self.client=Inference(path)
        live.log('STICKER_WEIGHTS',h)

    def edit(self,pose=None):
        super().edit(pose)
        self.panel.show_result(TARGET,True)

    def handle(self,cmd):
        if self.state!="EDIT" or (cmd not in ("any","random") and not cmd.startswith("id:")):
            return super().handle(cmd)
        if cmd.startswith("id:"):
            meta=json.loads((DATA/f"episode_{int(cmd[3:]):03d}"/"episode.json").read_text())
            assert meta['split']=="validation"
            pose=meta['pose_mm_deg']
        else:
            r=RADIUS*math.sqrt(random.random())
            a=random.uniform(0,math.tau)
            x,y=ORIGIN[0]+r*math.cos(a),ORIGIN[1]+r*math.sin(a)
            kind=random.choice(KINDS)
            yaw=random.uniform(-180,180) if kind=='standing' else random.uniform(-1.5,1.5)
            pose=Case(0,kind,x,y,yaw).pose()
            if cmd=="random":pose[3:]=self.place.pose[3:]
        self.place.apply(pose)
        self.panel.set_values(pose)
        self.select()

    def begin(self):
        super().begin()
        self.ready_deadline=time.monotonic()+120
        self.limit=720
        self.panel.result.text=TARGET
        self.touch_log=[]
        self.support_log=[]

    def update(self):
        if self.state=="SETTLING" and self.ticks>=self.settle-1:
            # On a cold shader cache, Kit may process hundreds of empty
            # updates before the first render product has completed.
            if not all(a.get_data().shape[:2]==(160,256) for a in self.cams.rgb):
                if time.monotonic()>self.ready_deadline:
                    raise RuntimeError("No RGB from the three cameras after 120 seconds")
                self.ticks=self.settle-2
                time.sleep(.015)
        super().update()

    def sense(self):
        self.touch_log.append(self.driver.time-self.driver.seen<.065)
        self.support_log.append(self.driver.ctrl.physics_steps-self.driver.table_tick<16)
        super().sense()

    def finish(self,fall=False):
        self.timeline.pause()
        if hasattr(self.timeline,"commit"):self.timeline.commit()
        final,_,gap=self.driver.observation()
        c=Case(-1,'manual',self.place.pose[0]*.001,self.place.pose[1]*.001)
        score=assess(c,np.stack(self.samples),np.stack(self.touch_log),final,gap,
                     np.array(self.support_log),self.driver.hit,self.place.corners)
        self.passed=bool(not fall and score['success'])
        reason=("Fell" if fall else "Missed pick" if not score['lifted'] else
                "Missed transfer" if not score['handoff'] else "Not upright" if not score['standing']
                else "Not released" if not score['release'] else "Unsettled" if not score['stable']
                else "PASS" if self.passed else "Placement failed")
        self.change("FINISHED","Run again or edit the starting pose.")
        self.panel.progress.text=f"{self.n/20:.2f} s   /   Lift {self.high*1000:.1f} mm"
        self.panel.show_result(f"{reason}   /   Centre error {score['center_distance_mm']:.1f} mm",self.passed)
        live.log('STICKER_RESULT',reason,score)

def check_ui():
    bench=StickerBench()
    try:
        for key in ("any","random","crown","id:58","id:10"):
            bench.handle(key)
        for _ in range(5):bench.update()
        bench.handle("run")
        for _ in range(2600):
            bench.update()
            if bench.state=="RUNNING" and bench.n>24:break
        assert bench.state=="RUNNING"
        bench.handle("pause")
        k=bench.loop.ctrl.physics_steps
        for _ in range(4):bench.update()
        assert k==bench.loop.ctrl.physics_steps
        bench.handle("pause")
        for _ in range(2400):
            bench.update()
            if bench.state=="FINISHED":break
        assert bench.state=="FINISHED"
        bench.handle("edit")
        assert bench.state=="EDIT"
        live.log("STICKER_UI_OK")
    finally:bench.close()

if __name__=="__main__":
    live.Workbench=StickerBench
    try:
        if CHECK:check_ui()
        else:live.main()
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    sim.app.close()
