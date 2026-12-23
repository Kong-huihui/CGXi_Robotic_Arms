"""Replay measured dataset commands on the sticker stage. No policy or hardware connection."""
import time
import traceback
import os
import sys
from scene import Factory, Teacher, recorded, DATA, MODE, ARGS, sim, np, omni, measure
from vla.collect import observed
import omni.physx

class Player:
    def __init__(self, first):
        self.factory=Factory()
        self.i=first
        self.sub=self.driver=self.loop=None
        self.running=False
        self.loaded=False
        self.rows=[]
        self.next_id=first
        self.start=False
        self.status="Loading"
        self.selected=None

    def unload(self):
        self.sub=None
        if self.driver:
            self.driver.events=None
            self.loop.pick=self.loop.ctrl=None
            self.loop.skin.update(np.zeros(4))
        self.driver=self.loop=None
        self.factory.tl.stop()
        for _ in range(4): sim.app.update()

    def load(self, i):
        if not (DATA/f"episode_{i:03d}"/"episode.json").exists():
            self.status=f"Episode {i} unavailable"
            return
        if self.loaded:self.unload()
        self.i=i
        self.case,self.plan=recorded(i)
        self.factory.place.edit(self.case.pose())
        self.factory.place.commit_for_physics()
        self.factory.tl.play()
        for _ in range(48): sim.app.update()
        self.driver=Teacher(sim.Controller(),self.plan)
        self.loop=sim.PhysicsLoop(self.driver.ctrl)
        self.loop.pick=self.driver
        self.sub=omni.physx.get_physx_interface().subscribe_physics_on_step_events(
            self.loop.before_step,pre_step=True,order=0)
        self.loaded=True
        self.rows=[]
        self.status=f"{self.case.kind}   |   {len(self.plan[0])/20:.1f} s"
        if self.selected is not None: self.selected.set_value(i)
        self.running=MODE=="replay"
        if not self.running:self.factory.tl.pause()

    def play_pause(self):
        if not self.loaded:return
        if len(self.rows)==len(self.plan[0]) and not self.running:
            self.next_id=self.i
            self.start=True
        elif self.running:
            self.factory.tl.pause()
            self.running=False
        else:
            self.factory.tl.play()
            self.running=True

    def seek(self,i):
        self.next_id=i%200

    def update(self):
        if self.next_id is not None:
            i=self.next_id
            self.next_id=None
            self.load(i)
            if self.start:
                self.start=False
                self.play_pause()
        if not self.running:
            sim.app.update()
            return
        driver=self.driver
        ctrl=driver.ctrl
        if ctrl.physics_steps%12==0 and ctrl.physics_steps//12==len(self.rows):
            self.rows.append((observed(driver)[1],driver.time-driver.seen<.065,
                              ctrl.physics_steps-driver.table_tick<16))
        self.loop.update()
        n=ctrl.control_points
        self.status=f"{self.case.kind}   /   {self.plan[2][min(n,len(self.plan[0])-1)]}   /   {n/20:.1f} s"
        if n==len(self.plan[0]):
            self.running=False
            self.factory.tl.pause()
            final,_,gap=driver.observation()
            pose,touch,support=map(np.stack,zip(*self.rows))
            score=measure(self.case,pose,touch,final,gap,support,driver.hit,self.factory.place.corners)
            print("REPLAY",self.i,score,flush=True)
            self.status="Standing on sticker   |   Released" if score["success"] else "Replay did not pass"
            if MODE=="replay": assert score["success"]

    def panel(self):
        import omni.ui as ui
        window=ui.Window("CGXi | Sticker demonstrations",width=398,height=212)
        with window.frame:
            with ui.VStack(spacing=6):
                ui.Label(" Recorded actions    /    20 Hz    /    Simulation only")
                with ui.HStack(height=29,spacing=4):
                    ui.Button("Previous",clicked_fn=lambda:self.seek(self.i-1))
                    self.selected=ui.IntField(width=66).model
                    self.selected.set_value(self.i)
                    ui.Button("Load",clicked_fn=lambda:self.seek(self.selected.get_value_as_int()))
                    ui.Button("Next",clicked_fn=lambda:self.seek(self.i+1))
                label=ui.Label("Loading")
                with ui.HStack(height=34,spacing=6):
                    button=ui.Button("Play",clicked_fn=self.play_pause)
                    ui.Button("Reset",clicked_fn=lambda:self.seek(self.i))
                with ui.HStack(height=28,spacing=3):
                    for name in ["Close up","Wide","Overhead","Left wrist","Right wrist"]:
                        ui.Button(name,clicked_fn=lambda n=name:sim.select_view(n))
        if MODE=="live":sim.select_view("Close up")
        return window,label,button

def main():
    player=Player(int(ARGS[0]) if ARGS else 4)
    verify="--verify-controls" in ARGS and MODE=="replay"
    if MODE=="live" or verify:window,label,button=player.panel()
    if verify:
        # Exercise the same control handlers with the visible viewport disabled.
        initial=player.i
        player.update()
        for _ in range(21):player.update()
        player.play_pause()
        steps=player.driver.ctrl.physics_steps
        for _ in range(8):player.update()
        assert not player.running and player.driver.ctrl.physics_steps==steps
        player.play_pause()
        for _ in range(6):player.update()
        assert player.driver.ctrl.physics_steps>steps
        player.seek(0 if initial else 4)
        player.update()
        assert player.i!=initial
        player.seek(initial)
        player.update()
        assert player.i==initial and len(player.rows)==1
        print("PLAYBACK_CONTROLS_OK",flush=True)
    while sim.app.is_running():
        start=time.monotonic()
        player.update()
        if MODE=="replay":
            if not player.running: break
        else:
            label.text=player.status
            button.text="Pause" if player.running else "Replay" if len(player.rows)==len(player.plan[0]) else "Play"
            time.sleep(max(0,1/60-(time.monotonic()-start)))
    if sim.app.is_running():player.unload()
    player.factory.close()

if __name__=="__main__":
    try: main()
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    sim.app.close()
